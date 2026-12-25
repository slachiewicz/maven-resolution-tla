# TLA+ model of Maven dependency resolution

`MavenResolution.tla` models how Maven 3 and Maven Resolver collect and mediate a dependency graph. The breadth-first algorithm abstracts Resolver’s skipper. See [FINDINGS.md](FINDINGS.md) for the measured agreement and limits.

Read [METHODOLOGY.md](METHODOLOGY.md) for what each check establishes, how to read state counts and how to investigate a mismatch.

## What is modelled

| Rule | Where |
|---|---|
| Nearest wins, first declaration breaks ties | `Collect`, checked by `NearestWins` |
| Nodes under a losing version take no part | losers are `skipped` and never expanded |
| Direct declarations always win | `DirectWins` |
| Exclusions apply to the whole subtree | `Selected`, `ExclusionsHonoured` |
| `optional`, `test`, `provided` are not transitive | `Selected`, `NonTransitiveScopes` |
| Root `dependencyManagement` overrides transitive version and scope | `MkChild`, `ManagedVersionWins` |
| Scope derivation (`JavaScopeDeriver`) | `Derive` |
| Scope widening on conflict (`JavaScopeSelector`) | `EffectiveScope` |
| Direct system jars are leaves | `DeclsOf`, checked by `SameWinners` and `ScopeAgreement` |
| Cycles terminate under fair collection | `Termination` in the fair configurations |

`MavenResolution.tla` does not model version ranges, classifier and type, managed or transitive `system` scope, relocations, management declared below the root, full cyclic scope mediation, and parent POMs or BOM imports (treat them as already flattened into `direct` and `managed`).

`Resolver.tla` is a second model that follows the Resolver classes step by step: collection with the child list pool, the descriptor cache and the skippers, conflict id ordering, conflict resolution and classpath order. It adds managed and transitive `system` scope, missing system files, cyclic conflicts, extension and classifier, wildcard exclusions, version ranges (`Versions.tla`) and relocations, and it predicts a result per Maven version, collector mode and dependency manager (classic or transitive). `MC_pipeline` and `MC_pipeline_conflicts` check that both models agree where their domains overlap. `Certificate.tla` checks winners against an independent definition.

`Effective.tla` comes before both. It builds the effective model of a project and of each descriptor from raw POMs: parents, properties, profiles, BOMs, duplicates, reactor modules and model-building errors. `checks/Predict.tla` passes the result to `Resolver.tla`.

## Models

| Files | What it checks |
|---|---|
| `MC_scenario.tla` + `MC_scenario.cfg` | A hand-built world with conflicts, filtering and management. `MatchesMaven` pins the exact result. Includes the `D 2.0` vs `D 1.0` example from Maven's *Introduction to the Dependency Mechanism*. Also checks `Termination` (liveness). |
| `MC_scenario.tla` + `MC_gotcha.cfg` | Expected to fail. `HighestVersionWins` is not a Maven rule, and TLC prints the trace where `d:1` beats `d:2`. |
| `MC_exhaustive.tla` + `MC_exhaustive.cfg` | Every world over 3 artifacts × 2 versions with at most one dependency per POM, two direct dependencies with scope and exclusion variants, and three management options: 5,647,152 worlds, including cycles, self-loops and diamonds. Safety invariants only. |

## Run

```sh
curl -LO https://github.com/tlaplus/tlaplus/releases/download/v1.8.0/tla2tools.jar
java -cp tla2tools.jar tlc2.TLC -config MC_scenario.cfg    MC_scenario.tla
java -cp tla2tools.jar tlc2.TLC -config MC_gotcha.cfg      MC_scenario.tla     # fails on purpose
java -cp tla2tools.jar tlc2.TLC -workers auto -config MC_exhaustive.cfg MC_exhaustive.tla
```

To add a case, copy `MC_scenario.tla`, change `MC_Direct`, `MC_Deps` and `MC_Managed`, and record the expected result in `Expected`. Verify it against a real build.

## Verify

```sh
sh checks/fetch-tools.sh       # once, or set TLA_JAR, EVERYSTATE, MAVEN_3_9 and MAVEN_3_10
sh checks/verify.sh models     # the models, the version order and the checks themselves
sh checks/verify.sh fast       # and the fast suite of worlds, as in CI
sh checks/verify.sh full
```

The corpus in [corpus/](corpus) holds 219 fixtures. 216 have a hand-derived classpath or error and the rule it rests on, three are regressions without one. Two expectations were corrected after their first run, see [P5](evidence/P5.md). `checks/corpus.py` compares expectation, model and Maven, including the effective models. With `--generated COUNT --seed N` it compares the model with Maven on pseudo-random worlds.

`checks/Harness.java` runs the Resolver of each distribution without maven-core, on the same repositories and with the session settings that Maven uses. It is the only way to run the transitive dependency manager of 1.9.27. `corpus.py` compares it with the model and with Maven and names the stage in which two sessions part. Worlds with a reactor or a model error are left out.

| Command | What it does |
|---|---|
| `python3 checks/corpus.py` | All fixtures on both distributions in every collector mode |
| `python3 checks/corpus.py --only NAME --keep DIR` | One fixture, keeping POMs, repository and logs in DIR |
| `python3 checks/compare.py` | Bounded configurations on TLC and everystate. TLC is the reference. |
| `python3 checks/corpus.py --generated 500 --seed 1 --kind rich` | Generated worlds: `plain`, `rich` (ranges, types, wildcards, relocations), `layered` (acyclic), `raw` (parents, properties, profiles, BOMs) or `managed` (management in every POM) |
| `python3 checks/versions.py` | Version order and ranges against the Resolver classes |
| `python3 checks/mutations.py` | Each rule broken on purpose, with the fixture that must notice |
| `python3 checks/shards.py run fast DIR --shard 0/4` | One of four shards of a suite. Writes reports into DIR |
| `python3 checks/shards.py reconcile fast DIR` | Checks that the reports of all shards cover the suite exactly once, and judges it |
| `python3 checks/test_shards.py` | Lost and overlapping shards and worlds, which the reconciliation must report |
| `python3 checks/test_lookups.py` | What the model reports as missing from a world, with a mutation per rule |
| `python3 checks/test_real.py` | The exporter and the backstop of the real projects, on made-up POMs |
| `REAL_CACHE=DIR python3 checks/shards.py run real DIR2` | Projects from Maven Central. Needs the files of `real/lock.json` in DIR, which `checks/real.py close` fetches |
| `python3 checks/real_faults.py DIR` | Faults planted in the model, which the real projects must notice. Output in `real/faults.txt` |
| `python3 checks/test_real_grafts.py` | Grafting on a made-up project, and whether `real/grafts.json` still fits the faults and fixtures |
| `python3 checks/real_grafts.py check DIR OUT` | Fixtures grafted onto real projects, compared with Maven. Needs the same DIR |
| `python3 checks/minimize.py WORLD SESSION` | Reduces a world on which model and Maven differ |

CI runs the fast suite in four shards on every pull request and on main. The full suite in eight shards, the original matrix and
MC_exhaustive start by hand from the Actions tab. [coverage/](coverage) records what each suite compared last. See
[METHODOLOGY.md](METHODOLOGY.md#shards-and-coverage).

## Independent mediation and Maven replay

Use Python 3.10+, a JDK with java and javac on PATH, the two unpacked Maven
distributions and the TLC jar above. Run from the repository root on Linux or macOS.

```sh
export TLA_JAR="$PWD/tla2tools.jar"
sh checks/matrix.sh /opt/apache-maven-3.9.16 /opt/apache-maven-3.10.3
```

Unset `REPLAY_CASE` before a full run. See [focused replay](METHODOLOGY.md#focused-replay) to preserve mismatch evidence.

For one distribution set MAVEN_HOME and run `python3 checks/check.py`.
Run `python3 checks/mutations.py` separately to test the winner invariant.
The matrix wrapper verifies both Maven/Resolver pairs and includes both commands.

| Config | What is compared |
|---|---|
| MC_reference | 256 single-version worlds, termination and exact winner paths against independent DFS enumeration |
| MC_conflicts | 3,456 worlds with managed versions, exclusions, scope and optional variants, competing branches and cycles |
| MC_scopes | 240 chains covering root and child scopes, optional flags and exclusions with exact expected outcomes |
| checks/Replay.tla | Sixteen single-world exports compared with real Maven across seven collector configurations |

Reference.tla traverses simple GA paths in declaration order, then mediates
eligible rows by depth and first DFS index. SameWinners checks GA, version and
declaration indices. Scope agreement is checked separately in the Maven fixtures.

The replay creates an isolated repository of POMs and empty jars, compiles a
local observation plugin, and runs Maven offline. Differences in test-resolution
coordinates, scopes, dependency trails or ordered compile/runtime/test jar
lists fail the run. The large safety command above is separate.

See [FINDINGS.md](FINDINGS.md) for observed results and [AGENTS.md](AGENTS.md)
for the remaining work and the evidence required for an upstream fix.
