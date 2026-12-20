# TLA+ model of Maven dependency resolution

`MavenResolution.tla` models how Maven 3 and Maven Resolver collect and mediate a dependency graph. The algorithm is a breadth-first collector with a skipper, as in Resolver's `BfDependencyCollector`. The invariants state the semantics declaratively, so TLC checks the queue-based algorithm against the rules rather than against itself.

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
| Cycles terminate | `Bounded`, `Termination` |

Not modelled: version ranges, classifier and type, `system` scope, relocations, management declared below the root, re-deriving the scopes of a widened winner's subtree, and parent POMs or BOM imports (treat them as already flattened into `direct` and `managed`).

## Models

| Files | What it checks |
|---|---|
| `MC_scenario.tla` + `MC_scenario.cfg` | A hand-built world that hits every rule. `MatchesMaven` pins the exact result. Includes the `D 2.0` vs `D 1.0` example from Maven's *Introduction to the Dependency Mechanism*. Also checks `Termination` (liveness). |
| `MC_scenario.tla` + `MC_gotcha.cfg` | Expected to fail. `HighestVersionWins` is not a Maven rule, and TLC prints the trace where `d:1` beats `d:2`. |
| `MC_exhaustive.tla` + `MC_exhaustive.cfg` | Every world over 3 artifacts × 2 versions with at most one dependency per POM, two direct dependencies with scope and exclusion variants, and three management options: 5,647,152 worlds, including cycles, self-loops and diamonds. Safety invariants only. |

## Run

```sh
curl -LO https://github.com/tlaplus/tlaplus/releases/download/v1.8.0/tla2tools.jar
java -cp tla2tools.jar tlc2.TLC -config MC_scenario.cfg    MC_scenario.tla
java -cp tla2tools.jar tlc2.TLC -config MC_gotcha.cfg      MC_scenario.tla     # fails on purpose
java -cp tla2tools.jar tlc2.TLC -workers auto -config MC_exhaustive.cfg MC_exhaustive.tla
```

To add a case, copy `MC_scenario.tla`, change `MC_Direct`, `MC_Deps` and `MC_Managed`, and write the result you expect from `mvn dependency:tree -Dverbose` into `Expected`.
