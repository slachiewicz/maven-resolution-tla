# How to interpret a resolution check

Start with the claim you want to make. Each row below needs different evidence.
The [run report](FINDINGS.md) records the measured bounds and versions. The
[README](README.md) contains the setup and [AGENTS.md](AGENTS.md) tracks gaps.

| Question | Evidence | Limit |
|---|---|---|
| Can collection violate an invariant? | TLC explores the states reachable from the worlds in a particular configuration. | Only properties named in that configuration are checked. |
| Can collection run forever? | Check `Termination` under `Spec` with weak fairness for `Collect`. | A bounded retained set alone permits stuttering. MC_exhaustive checks safety only. |
| Does traversal change the winning dependency? | `SameWinners` compares the queue algorithm with a separate DFS enumeration and mediation pass. | The two algorithms share an input representation and assumptions. They can agree on a wrong rule. |
| Does a real build agree? | Run the Maven observer against the same declarations, then compare the reported artifacts, trails and classpaths. | Results apply to those fixtures, versions and flags. |
| Is the discrepancy an upstream defect? | Reproduce it outside the translator, establish the intended rule, isolate the responsible stage and add a failing upstream test. | A trace alone cannot assign fault. |

## From a world to a build

1. A world contains ordered root dependencies, a map from artifact and version to
   published dependencies, and effective root management. GA means groupId and
   artifactId. The fixtures use one group, ordinary jars and integer versions.
   A path such as `<<2,1>>` means the first declaration under root dependency two.
   Indices refer to the original declarations, including filtered siblings.
2. The breadth-first model expands the first eligible occurrence of a GA.
   Later occurrences can contribute scope information. The declaration that
   wins the version and the path that widens the scope can differ.
3. Reference.tla walks declaration paths in preorder, cuts repeated GAs on
   each path and keeps competing branches. A separate pass chooses the first
   eligible entry at each depth whose parent survived. It compares GA,
   version and declaration path. It does not use Children, Selected or MkChild.
4. For one fixture at a time, Replay.tla exports inputs and terminal results.
   The Python harness writes POMs and empty jars into a temporary local
   repository. Maven receives the inputs only. An observation plugin asks
   Maven for test dependency resolution and reads the resulting MavenProject.
5. The comparison sorts artifact tuples and winning trails because these
   checks concern membership and ancestry. It preserves order for compile,
   runtime and test classpath jars. The expected order is declaration-path
   preorder, with scope filters implemented in Python. Project output
   directories, omitted-node explanations and actual jar contents are outside
   this comparison.

## The corpus

A fixture lists its POMs, the expected classpaths and the reason. The model
gets the POMs without the expectation. Maven gets the same POMs. A run
reports three comparisons: expectation with model, model with Maven, and
expectation with Maven. For generated worlds only the second one exists.
The first and the third count for the session `expectation` alone.
The Resolver alone is a fourth source. It takes the project's effective
dependencies from the model and reads the descriptors itself.

`expected` is for the classic dependency manager. `transitive` is for the
other one, or `same`. Without it a fixture says nothing about that manager.

A difference between two sessions gets the first of four stages in which they
part: effective inputs, session configuration, collection, transformation.
Between versions the collector and the skipper are made equal first. If the
difference vanishes, it is one of session configuration.

The expectation comes from source, documentation or a separate build. If
Maven contradicts it, find the statement in the source that the derivation
missed and quote it in the reason. The log of a corrected expectation is kept
in FINDINGS.md. Do not fill in the observed output.

Worlds are batched. Each one has its own groupId, repository entries and
reactor module, so that they share the Maven process and nothing else. Model
and Maven input come from one parser (`dependency` in checks/corpus.py). An
error there would affect both sides equally.

Besides the classpaths the comparison covers scopes, winning trails and the
collected graph before conflict resolution, taken from a second collection
with the transformer removed. This shows whether a difference starts in
collection or in transformation.

Maven is not always deterministic. Where a version range is involved, the
model computes three orders of the worker threads. If they lead to different
results, the comparison is counted as timing-dependent and passes if Maven
gave one of them. Such a pass is weaker than the others.

## Shards and coverage

Every world has an ID that does not depend on the run: the name of a fixture, or kind, seed and number, like `raw-1-104`.
The SHA-256 of the ID modulo the number of shards selects the shard. A case is one world in one session, and it has exactly
one outcome:

| Outcome | Meaning | Fails |
|---|---|---|
| agreed | The results are the same. | no |
| timing | Maven gave one of several results that the model allows. | no |
| mismatched | The compared sources contradict each other. | yes |
| unknown | Maven or the harness gave no result, or one that corpus.py cannot read. | yes |
| excluded | Not run, with a reason: a reactor or model error in the harness, a manager that 3.9.16 cannot set, no expectation, outside Certificate.tla, too large for everystate. | no |
| timed-out | No result in time. | yes |

The first three are the compared cases. The sessions `everystate` and `certificate` concern the model alone. Those
of Maven and the harness compare them with the model and with each other. `expectation` fails if the model, Maven or the
harness contradicts the expectation, so a wrong expectation is one mismatch per fixture and none of Maven.

`checks/shards.py reconcile` derives worlds, content digests and sessions from the repository again and counts the cases itself.
Each world must be in the right shard and only there, with an outcome in every session, and all shards must have used the
same sources and tools. A shard that crashed leaves no report and counts as missing.

`coverage/SUITE.json` keeps the totals and every case that did not simply agree, with the digests of sources and tools. A case that
was compared there must stay compared. After an intended change, record it again with `reconcile SUITE DIR --record`. DIR can
hold the reports that CI attaches to a run. Recording does not make a mismatch pass. MC_exhaustive is one TLC run and is not
divided.

`checks/minimize.py` removes parts of a world while the same field differs. Its output is an entry for
corpus/regressions.json. `origin` names the unreduced world, its digest, the session and what differed.

## Real projects

`real/selection.json` was committed before any of its projects was read. It takes one artifact per group from the managed
dependencies of a Spring Boot BOM. These are curated JVM libraries, so the result does not describe Central as a whole.
Ranks 1 to 60 are the run set. The hold-out is run once, after the model is frozen.

The model decides which POMs a world needs. `lookups.json` names what any session looks up in vain, including losers of a
conflict, whose absence no result shows. The closure ends when everything it names is there or does not exist. `real/lock.json`
has the digests and the absent names. Only the metadata that ranges use are kept as files.

Two checks do not use the model. Maven gets the original POMs from a local server, and a request that fails without being in
the lock is a fault of the closure (`closure` sessions). Its result must equal the one for the translated world (`original`
sessions). A plugin that defines a packaging is replaced by one that does nothing else.

A project that cannot be translated is excluded with a reason from the closed list in `checks/real_export.py`. Each project is
a published POM, built as the root of a build. This is not how its users resolve it.

### The profile rule and its history

The rule of the plan was: a profile that depends on the JDK, the system or a file is left out only if it has no
dependencies, management or properties. Otherwise the project is excluded. The plan also said to stop and report if fewer than
30 of the 60 projects can be compared.

The rule was changed after the first run had started, when it had excluded rank 2 (jmustache) because of a JDK profile of junit
that only sets a property of the compiler. Now such a profile may have only properties, `build`, `reporting`, `modules` and
`pluginRepositories`, and no field that the model reads may use one of its properties. Everything else excludes the project.
The lock lists the profile as `unread`.

Under the literal rule 26 projects of the run set were compared. With the three that timed out it would be at most 29. So by the
plan the comparison is too thin, and the change of the rule was not independent of the data. Ranks 1 to 60 are therefore
exploratory. The hold-out is the only confirmatory result.

### Rules for the hold-out

Fixed before the hold-out was run:

- It runs once, with the code, the limits and the lists of the last run of ranks 1 to 60. The `environment` of
  `coverage/hold-out.json` must equal the one of `coverage/real.json`.
- The limits stay as in `real/limits.json`: 20 minutes and 5 GB for each process of TLC.
- The reasons for an exclusion are those of `REASONS`, and the build extensions with a stand-in those of `EXTENSIONS` in
  `checks/real.py`. Neither list changes afterwards.
- The headline counts the sessions of Maven only, with the default collector of each version. `closure`, `original`, `everystate`,
  `certificate` and `harness` are checks beside it.
- Projects under the literal rule (`literal`) and those that only the changed rule admits (`unread-only`) are reported separately.
- The line of 30 projects applies to `literal`, as in the plan. The result is reported on either side of it.
- A project that times out counts as not compared, and is listed by name.
- Agreement on a classpath, on an empty graph and on an error are counted apart.
- A project on which a program of this repository fails counts as not compared too, and is listed. It is not repaired.
- A mismatch is reported as it is. Neither the model nor the rules change because of it in this comparison.

Not everything about the hold-out was unknown. The POMs of eight of its projects were already fetched as dependencies of the run
set: jakarta.jms-api 3.1.0, gson 2.14.0, freemarker 2.3.35, commons-pool2 2.13.1, htmlunit3-driver 4.51.0, jakarta.xml.soap-api
3.0.2, jakarta.transaction-api 2.0.1 and httpcore5 5.4.4. Those of gson and htmlunit3-driver are in no lock, because their
closures ended with an exclusion or a timeout. The other six were part of compared worlds, but not as the root.

### Result of the hold-out

It ran once, on 2026-12-25, with the environment of `coverage/real.json`. 34 of 64 projects were compared, and all 102 Maven
cases agree. 19 of the projects are under the literal rule, again fewer than 30. 13 of those have a graph that is not empty, with
at most 20 nodes. The other 15 have up to 209 nodes. No project compared in either set uses a version range. Six of the 34 are
among the eight whose POMs were already fetched, listed above.

`real/faults.txt` shows what the run set can notice. Four faults were planted in the model. Of the runs with projects that only
the changed rule admits, 27 of 64 noticed the fault. Under the literal rule it was 1 of 32, because those graphs have at most 7
nodes, and 17 of the 26 projects have none.

The digests in the lock are those of a mirror. Central answered 429 when a sample of them was to be compared, so that is not
done. Central confirms that all four POMs listed as absent do not exist: the two of org.glassfish.jaxb, awaitility-test-support
and cache2k-testing.

A project with any POM in its closure that declares a repository other than Central is excluded. In the hold-out that is
19 of 64 projects, so the result says nothing about such projects. This is a limit of the test setup, not a finding about the
model. Two of the 19 (webjars-locator-core and ehcache-clustered) are excluded for a version range together with a
snapshot-only repository, which the text of the reason does not describe.

The frame is one BOM. Neither set says how the model does on projects outside of it.

### Grafts: what a real project can notice

Agreement on a real project says little if a wrong model would agree too. `checks/mutations.py` has 88 wrong models, each with one
rule broken and a fixture that detects it. Most real projects do not use the rule in question, so as they are they notice few of
these faults (`real/unedited.json`).

`checks/real_grafts.py` therefore grafts the fixtures onto the locked projects. The dependencies, rules and relocations of a
fixture go into the POM of the project, before its own. The artifacts of the fixture become further versions of POMs that the
project has, preferably of its graph. They keep their own parents, properties and dependencies. If there are too few, an
artifact gets a POM of its own. So a rule that was tried in a world of three POMs has to hold among those of a real project.

- A graft is chosen because a fault gives it another result than the model does. Maven takes no part in the choice, which was
  written to `real/grafts.json` before the first comparison. There are up to four projects per fault, and one for every
  other fixture without a reactor or a command line.
- Maven then judges the graft. If it agrees with the model, it contradicts the fault, because the two differ.
- A fault is out of reach if its fixture needs a reactor or a command line, or shows nothing with the default collectors. The
  reason is listed for each. Only the fixtures and `verify.sh full` cover those.
- Projects with more than 60,000 characters of input, and those without a dependency, get no graft.
- The hand-derived expectation of a fixture does not carry over, since the project changes the result. So a graft compares
  model and Maven only.

This is not a sample of anything. The grafts are built to be hard, and no project looks like them. They show that the rules hold
in real surroundings, not how often a real build meets them. The hold-out had been run and recorded before, and its projects are
used here like the others.

Result, 2026-12-25 (`coverage/real-grafts.json`):

| | Unedited, 80 projects | Grafts, 41 projects |
|---|---|---|
| Faults noticed, of 57 within reach | 9 | 57 |
| Maven cases that agree with the model | 234 of 234 on 78 projects | 1,005 of 1,005 on 335 grafts |

In 82 of the 335 grafts the build fails with the default settings of 3.10.3, and Maven names the cause that the model predicts.
31 faults are out of reach: 14 need a reactor, 7 a command line and 10 another collector setting or manager. In 12 grafts
on three small projects the only real POMs are the project and its parent, because the project has no other to spare.

## Reading the numbers

- **Worlds** count input assignments. MC_exhaustive uses seven POM choices
  for each of six GA/version keys, sixteen root variants and three management
  choices. This gives 7⁶ × 16 × 3 = 5,647,152. The POMs have at most one
  nonoptional compile edge. The generator does not cover arbitrary POMs.
- **Distinct states** count visited model states, including intermediate
  queues for the same world. Generated states include repeated successors.
  Neither number counts Maven invocations.
- **Maven comparisons** count fixture and configuration pairs. Each fixture
  runs three ways on Maven 3.9.16 and eight ways on 3.10.3. Repeated settings
  exercise related code. Do not treat the pass ratio as a probability of
  correctness or a measure of production coverage.
- **Completion** requires the final TLC success message and an empty queue
  for a positive exhaustive run. A progress line, timeout, out-of-memory
  error or interrupted check gives an incomplete result. Record the TLC
  fingerprint collision estimate alongside large runs. It concerns possible
  state deduplication errors, not the chance of a Maven bug. For stronger
  confidence repeat with a different fingerprint polynomial.

## Worked example

In Wide, the first route to u goes through a test dependency. A second route
widens u to runtime. A compile child x below u must also be on the runtime
classpath in this fixture. The original model selected the correct versions
and paths but left x at test scope. A winner-only comparison would pass.
Maven returned runtime, so the model was corrected and the fixture retained.
This is why the large safety count cannot certify scope behavior.

## Failure triage

| Signal | Interpretation and next check |
|---|---|
| HighestVersionWins fails in MC_gotcha | Expected negative control. Require TLC exit 12 and the named invariant. A parse error or a different violation fails the check. |
| A mutation survives | Check the mutation target and fixture reachability. Dropping a child, reversing the root order and treating provided as a leaf must each violate SameWinners. |
| SameWinners fails | Find the first differing declaration index. Compare parent survival, selector input, managed version and cycle cutoff in both algorithms. |
| Maven differs across modes | Hold POMs and distribution fixed. Change one collector flag at a time. Compare raw dependency graphs before and after conflict resolution. |
| Maven differs across distributions | Both Maven and Resolver changed. Verify effective POMs and session settings before attributing the difference to either project. |
| All modes disagree with TLC | Verify the exported world, generated POMs and classpath projection. Compare the smallest reproducer with source and an independent integration test. |

## Reproduce and report

Run from the checkout root with the dependencies in README.md. The matrix
stops on the first failure. Preserve the exit status if capturing a log.

```sh
unset REPLAY_CASE
export TLA_JAR="$PWD/tla2tools.jar"
sh checks/matrix.sh /opt/apache-maven-3.9.16 /opt/apache-maven-3.10.3
java -XX:+UseParallelGC -Xmx4g -cp "$TLA_JAR" tlc2.TLC -workers 7 \
  -config MC_exhaustive.cfg MC_exhaustive.tla
```

Record the tested commit, fixture or generator bounds, configuration,
TLC version and fingerprint, JDK and compiler, distribution, bundled
Resolver, flags, counts and skipped checks. For a mismatch, save the first
divergent path, expected and actual output, and a minimized fixture with a
nearby passing control. Keep a regression
for every correction and rerun both the focused case and adjacent checks.

## Focused replay

Use the fixture name from the log. This command runs the common TLC checks
and one named Maven fixture across the selected distribution's collector modes.

```sh
MAVEN_HOME=/opt/apache-maven-3.10.3 REPLAY_CASE=SystemFile \
  REPLAY_FAILURE_DIR="$HOME/maven-replay-failures" python3 checks/check.py
```

The optional directory receives a unique copy of the temporary workspace
on a check exception. For an observation mismatch, read case.txt, invocation.txt,
failure.txt, world.json, pom.xml and maven.log. Earlier failures may have
only a subset. Generated system paths are absolute and refer to the original
temporary directory. Rerun the named case to regenerate valid paths.
Review captured logs and paths before sharing. Leave generated repositories
out of Git. A successful focused run covers only the named fixture.

## Interpreting scope tests

MC_scopes uses one chain a → b → c. It varies five direct scopes, four
ordinary child scopes, two independent optional flags and three exclusion
choices. The 240 outcomes are checked by a separate table against Resolved.
This table covers neither diamonds nor conflict ordering. The Maven replay
pairs exercise those separately.

SystemFile and ProvidedFile use the same published descriptor. The former
must use the specified external file, even though a repository jar has the
same name. The latter must retain the descriptor's child. DirectOptional and
NestedOptional check visibility in this project's resolution. They do not
establish what a downstream consumer sees in a published POM.
