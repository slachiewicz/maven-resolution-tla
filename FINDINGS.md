# Resolution audit, 2026-12-21

See [METHODOLOGY.md](METHODOLOGY.md) for the comparison rules and how to interpret failures.

## Verification gate, 2026-12-24

The models of priorities 1 to 4 were checked again before further work. Details are in the evidence folder.

| Check | Result | Evidence |
|---|---|---|
| CI, three pull requests, default modes | passed, 0 mismatches | [G0](evidence/G0.md) |
| Rerun from a fresh clone: compare.py, mutations.py, versions.py | 8 of 8 configurations agree, 48 of 48 mutations detected and 4 of 4 refuted, 8,816 version checks without a mismatch | [heavy](evidence/heavy.md) |
| 120 fixtures and 1,600 generated worlds with unused seeds, 7 modes | 12,040 comparisons, 0 mismatches, 0 timeouts | heavy |
| MC_exhaustive | no violation in 27,692,448 states, same counts from TLC and everystate | heavy |
| Blind derivation from the sources | 36 of 36 agree | [V4](evidence/V4.md) |
| Sabotaged expectation, observer and model | all three detected | [V5](evidence/V5.md) |
| Timing-dependent worlds, 10 runs on 7 modes | 350 of 350 match a result that the model allows | [V6](evidence/V6.md) |

### What is weak

As of the end of priority 4. The gate itself found the first two points in a worse state, see V5.

- **Errors rest on fixtures only.** The cause and the failing artifact are compared since [P4a](evidence/P4a.md), and the
  effective model of failed worlds too. But no generated raw world fails: all 900 of seeds 11 to 13 are valid, with all
  their descriptors. 37 fixtures cover the errors of model building. Which dependency an `invalid` concerns is not compared.
- **The harness has blind spots.** Fixes 1 to 5 of V5 are applied. Open are 6 to 10, 12 to 14, and 11 for `endless`: classpaths are compared by file
  name, paths without group and type, the collected graph comes from a second collection, and batched worlds were not
  compared with separate runs beyond six plain ones. Descriptors are read again after the resolution, so what the
  collector itself read is not recorded.
- **The certificate covers little.** It certified 113 of 181 fixtures and 136 of 900 raw worlds. Elsewhere only Maven
  itself confirms the model, and nothing independent says that the result is the intended one.
- **The blind test is not independent.** The agent is of the same model family as the authors and read the same sources.
  A shared misreading would not show. It covered 18 fixtures and the default modes, and none of the 61 fixtures added since.
- **MC_exhaustive concerns MavenResolution.tla only.** It says nothing about Resolver.tla, Effective.tla or Maven.
- **Timing is only partly confirmed.** Maven never showed the `last` order on its own. One collector thread is no
  stable reference: bf of 3.9.16 rejects the value, and 3.10.3 fails for some projects with "Recursive update". The
  model does not describe this setting. If two descriptors are broken, 3.9.16 sometimes reports only one of them.

### Decision: go

There is no unexplained mismatch. The failures with one thread are explained by the Resolver sources and need a
setting outside the modelled modes. The gate supports successful resolutions within the stated bounds. It does not
support claims about which error Maven reports. Fixes 1 to 5 of V5 should come first, because new error, reactor or
timing cases would otherwise pass without being tested. A mismatch that they uncover reopens this decision.

Update: the fixes are in (P4a). The mismatches that followed are explained and corrected in the model (P4a, P4b, P4e),
except that 3.9.16 can lose one of two broken descriptors. There the model states both, and no fixture covers it.

## Priority 6: shards and coverage, 2026-12-24

Same versions and models as priority 5. No rule and no expectation changed. How it works:
[METHODOLOGY.md](METHODOLOGY.md#shards-and-coverage). Runs: [P6](evidence/P6.md).

- The suites of `verify.sh` run in shards, selected by the hash of the world ID. CI runs the fast one in four.
- The reconciliation derives the suite from the repository again. checks/test_shards.py breaks the reports in 19 ways, among
  them a missing shard, an overlapping shard and a lost world, and each is reported.
- Cases are counted per world and session. Earlier sections count a "mismatch" per message, and "compared" there includes
  results that could not be read.
- An exclusion has a reason and is counted. A quarter of the cases of the fast suite are exclusions, most of them the transitive
  manager in Maven 3.9.16 and worlds outside Certificate.tla or without an expectation.
- For generated worlds everystate gets those with a number below 120, except large graphs. Before, it got the first 100 small ones.
- corpus/regressions.json has the reduced form of raw-1-104, which led to a correction of the model in priority 5.

| Suite | Requested | Agreed | Timing | Mismatched | Unknown | Excluded | Timed out |
|---|---:|---:|---:|---:|---:|---:|---:|
| fast, default modes | 12,309 | 9,034 | 16 | 16 | 0 | 3,243 | 0 |
| full, all modes | 115,289 | 94,354 | 108 | 52 | 0 | 20,775 | 0 |

The mismatches in this table all come from the two wrong expectations of priority 5, corrected afterwards (b53b206). matrix.sh and
MC_exhaustive passed as well.

Since then a wrong expectation counts only for the session `expectation`, not for Maven and the harness as in this table. The
fast suite was run and recorded again after that: 9,050 agreed, 16 timing-dependent, 0 mismatched.

The full suite, matrix.sh and MC_exhaustive were run again on main at b7bf4ce, with the vendored tla2tools.jar: 94,406 agreed,
108 timing-dependent, 0 mismatched, 0 unknown, 20,775 excluded, 0 timed out. matrix.sh and MC_exhaustive passed.
coverage/full.json is this run. Details: [heavy](evidence/heavy.md#full-checks-on-main-with-the-vendored-jar-2026-12-25).

## Priority 5: management and the standalone harness, 2026-12-24

Maven 3.9.16 with Resolver 1.9.27 and Maven 3.10.3 with Resolver 2.0.27. Maven 4 is excluded: neither its Resolver
version nor its model builder is covered here. Predictions, harness and attribution: [P5](evidence/P5.md).

Both Maven versions set ClassicDependencyManager. Only 3.10.3 can replace it, with
`-Dmaven.resolver.dependencyManagerTransitivity=true`. The key is read in
`DefaultRepositorySystemSessionFactory.newRepositorySessionBuilder` of maven-core 3.10.3. No jar of 3.9.16 contains it, so
the transitive manager of 1.9.27 is reachable only outside Maven.

"Level" is the depth of the POM that states a rule, 0 for the project.

| Rule | 1.9.27 | 2.0.27 | Source | Fixtures |
|---|---|---|---|---|
| Classic: rules of the project only | same | same | ClassicDependencyManager.deriveChildManager | every fixture without `transitive` |
| Classic and transitive: version, scope, path and optional from depth 2, exclusions from depth 1 | same | same | manageDependency, isApplied | managed-scope-leaves-direct-alone, exclusions-from-both |
| Transitive: rules of every POM on the path, the one nearest to the root wins | same | same | TransitiveDependencyManager.deriveChildManager, AbstractDependencyManager.deriveChildManager | intermediate-management*, root-management-beats-intermediate, outer- and inner-intermediate-* |
| Version rules for the POM's own dependencies | applied | not applied | manageDependency; getManagedVersion | intermediate-management-of-own-dependency |
| Scope and optional rules below the root | applied, and final | ignored | deriveChildManager; TransitiveDependencyManager.isInheritedDerived | intermediate-scope, intermediate-compile-below-test, intermediate-system-scope |
| Exclusions add up over all levels, own level included | same | same | manageDependency; getManagedExclusions | intermediate-exclusion*, managed-exclusions-of-two-levels |
| A lower level adds exclusions to the set of a higher one | yes, so siblings see them | no | deriveChildManager (computeIfAbsent on a copied map); Holder | managed-exclusion-after-sibling and controls |
| Paths of system dependencies from any level, own level included | same | same | manageDependency; getManagedLocalPath | intermediate-system-path* |
| Child lists are shared if the managers are equal | equal includes the depth | a manager without new rules is reused | equals; deriveChildManager | cycle-child-list-with-both-managers |
| bf asks for a child list with the parent's manager first | no | yes | BfDependencyCollector.doRecurse, speculativeKey | shared-list-with-other-manager |
| After a relocation to another version bf does not manage the versions of the children | yes | yes | BfDependencyCollector.processDependency, doRecurse | version-relocation-* |
| The selector sees the managed scope and optional after a relocation | same | same | processDependency of both collectors | managed-optional-relocated, managed-provided-relocated |
| Below a managed winner the scope that it got in the mediation counts | same | same | ConflictResolver.State.deriveScope, setScope | managed-scope-widened* and control |

### What it means for a build

- With the default settings of both Maven versions, a project's managed version is ignored for the dependencies of an
  artifact that was relocated to another version. The df collector applies it. Draft 6.
- The transitive manager of 3.10.3 gives the predicted result in every fixture. With bf a child list can come from
  another manager, and then a rule is lost. Draft 7.
- The transitive manager of 1.9.27 is a different one. It overrides explicit versions of a POM's own dependencies, takes
  scopes from any level and lets exclusions reach siblings. Draft 8. No Maven version uses it.

### Where the sessions part

Every difference is attributed to a stage by `corpus.py`, see the table in P5. Between the managers it is always the
session configuration, and it shows in the collected graph. Between the versions with the classic manager there are
8 fixtures: 1 effective inputs, 3 session configuration, 2 collection, 2 transformation. Fixtures with a reactor or a model
error cannot run in the harness and are not counted.

### Corrected in the model

From the source, before Maven ran: the version flag of bf after a relocation, and managed optional. After a mismatch in a
generated world: the scope below a managed winner.

### Two wrong expectations

root-scope-with-both-managers and version-relocation-keeps-scope-management left a runtime dependency out of the test
classpath. The source contradicts them, and so did model and Maven. They were corrected after the run, with the
maintainer's approval (b53b206), and count as wrong predictions. The results below are from before the correction.

### Results

| Check | Result |
|---|---|
| 218 fixtures, 11 modes in Maven and 14 in the harness | 2,398 and 2,338 compared, 5 timing-dependent, 134 mismatches, all from the two wrong expectations |
| Generated managed, raw and rich, seed 21, 700 worlds, all modes | 7,700 with Maven and 9,800 in the harness, 0 mismatches |
| `verify.sh fast` | exit 1 at the corpus step for the same two fixtures. The later steps pass on their own, 2,700 generated comparisons with Maven |
| Mutations | 91 lines of detected faults, 18 for the manager, 4 refuted by the certificate |

`verify.sh full`, matrix.sh and MC_exhaustive were not run.

## Priority 4: effective inputs, 2026-12-24

Effective.tla builds the effective model from raw POMs, without using Resolver.tla. Sources: maven-model-builder,
maven-core and maven-resolver-provider of 3.9.16 and 3.10.3. Same Resolver tags and flags as priority 2. Details:
[P4a](evidence/P4a.md), [P4b](evidence/P4b.md), [P4c](evidence/P4c.md), [P4e](evidence/P4e.md).

| Rule | Source | Fixtures |
|---|---|---|
| Inheritance: the child wins, the parent's entries follow | DefaultInheritanceAssembler | child-replaces-inherited, grandparent-*, version-from-grandparent |
| Properties, and where -D comes in | AbstractStringBasedModelInterpolator | command-line-*, revision-fills-descriptor, parent-version-* |
| Profiles by default, id and property | DefaultProfileSelector, DefaultProfileInjector | default-profile*, profile-* |
| BOM order: own entries, then the first import | importDependencyManagement, DefaultDependencyManagementImporter | import-first-wins, import-reversed, own-management-beats-import, nested-import |
| Duplicates: the last wins in the place of the first | DefaultModelNormalizer, ModelMerger | duplicate-* |
| Management fills version, scope, path and exclusions | DefaultDependencyManagementInjector | management-*, managed-exclusions-* |
| Reactor modules replace published POMs | ReactorReader.findModel, ProjectModelResolver | reactor-*, import-of-reactor-module |
| A module's own relocation is ignored | DefaultArtifactDescriptorReader.loadPom | relocation-in-reactor-module and controls |
| A missing parent ends the first phase, an error in any module fails the build | DefaultModelBuilder.build, DefaultProjectBuilder.build | parent-missing-*, reactor-sibling-* |
| An invalid BOM fails its importer and manages nothing | importDependencyManagement, validateEffectiveModel | import-bom-* |

### Differences between versions

- A duplicate declaration in a POM of the build is a warning in 3.9.16 and an error in 3.10.3 (duplicate-last-wins).
- 3.10.3 fills a descriptor from -D only for names like revision. 3.9.16 does so for every name
  (command-line-fills-descriptor).
- In 3.9.16 a descriptor can get a BOM as it was built for a project. With -D the classpath of one module then depends on
  what another module imports (bom-cached-by-module). 3.10.3 keeps the two apart.

Nothing was reported upstream.

### Corrected in the model

After a mismatch with Maven: BOMs cached between projects and descriptors (P4b). From scratch worlds and the source: the
missing parent and invalid modules (P4a), invalid BOMs and relocated modules (P4b). From the source alone: the
management of a failing BOM (P4e). In P4a to P4e no expected classpath or outcome was changed after a run. P4a added
the cause to expected failures, and P4c repaired the POM of one fixture.

### Results

| Check | Result |
|---|---|
| All 181 fixtures on 7 modes, 116 of them for effective inputs | 1,267 compared, 3 timing-dependent, 0 mismatches, 0 timeouts |
| Generated raw, seeds 11, 12 and 13, 300 worlds each, 7 modes | 6,300 compared, 0 mismatches, 0 timeouts |
| `verify.sh fast` | passed, 362 fixture and 1,500 generated comparisons in the default modes, 0 mismatches |
| Mutations | 73 detected, 4 refuted by the certificate, and the harness faults reported |

For every world this covers the ordered effective dependencies and management of the project and of each descriptor.

### Not run and left

`verify.sh full` was not run on this state. Raw worlds were run in all modes, the other generated kinds only in the
default modes, and matrix.sh and MC_exhaustive not at all.

Left: generated worlds with modules, missing POMs and invalid BOMs, cyclic expressions, environment variables, profile
activation by JDK, OS or file, and parent version ranges. Maven 4 is out of scope.

## Priority 3: identity, ranges and relocations, 2026-12-24

Same tags and flags as priority 2. Bounds: numbers below ten digits in
versions, no min and max markers, metadata from the local repository, no
cyclic relocations, no sets of more than twelve children per conflict id.

| Rule | Source | Fixtures |
|---|---|---|
| Identity is group, artifact, extension, classifier | ConflictMarker.Key, AbstractDependencyManager.Key | classifiers-coexist, type-and-classifier-same-id, management-needs-same-classifier |
| Types: file name, classpath, traversal | artifact handlers of maven-core, FatArtifactTraverser | war-is-opaque, pom-type-is-traversed, sources-off-the-classpath, ejb-client-file-name |
| Wildcard exclusions | ExclusionDependencySelector | exclude-everything, exclude-a-group, exclude-other-group, exclusion-covers-classifiers |
| Order and ranges | GenericVersion, GenericVersionRange, UnionVersionRange | range-*, exact-range-ignores-metadata, union-of-ranges |
| Ranges are hard constraints | NearestVersionSelector | hard-constraint-*, contradicting-constraints, overlapping-ranges, constraint-of-a-loser |
| Relocations | DefaultArtifactDescriptorReader.loadPom, collectors, ConflictMarker | relocation-*, no-relocation-no-common-group, range-with-relocated-* |

Certificate.tla extends the independent reference to the new identities and
to ranges. It states what winners must satisfy and shares no operator with
Resolver.tla. It covers worlds without cycles, relocations and local paths.

### Differences between versions and modes

- 1.9.27 does not exempt ranges in the skipper. A winning range version can
  lose its dependencies in default mode (range-winner-loses-children). Fixed
  in 2.0.27.
- After a relocated version 1.9.27 ignores the rest of a range
  (range-with-relocated-version). Fixed in 2.0.27.
- A range below a losing POM can constrain an unrelated plain version. This
  shows in the default mode of 3.10.3, not of 3.9.16
  (range-leaks-into-plain-version).
- The same project can give different classpaths from run to run
  (range-answer-race). See draft 4.
- A cycle can survive conflict resolution in 3.10.3 and end in a
  StackOverflowError (cycle-survives-resolution). See draft 5.
- 2.0.27 compares a leading number with a leading word directly. 1.9.27
  compares paddings.

### Corrected in the model after Maven contradicted it

- df of 1.9.27 also returns after a relocated version.
- A relocated range version that closes a cycle keeps its former version for
  the version selector.
- An answer for a range also covers its versions, at a time that depends on a
  worker thread.
- Merged conflict groups get new numbers, which changes the order in which
  cyclic groups are processed. This also removes the limit of ten conflict
  ids noted under priority 2.

### Results

| Check | Result |
|---|---|
| Fixtures, 65 on 7 modes | 455 compared, 3 timing-dependent, 0 mismatches, 0 timeouts |
| Generated rich, seeds 6 (400 worlds), 7, 8 and 9 (500 each), 7 modes | 13,300 compared, 0 mismatches, 0 timeouts, 11 timing-dependent |
| Generated layered, seed 2, 500 worlds, 7 modes | 3,500 compared, 14 timing-dependent, 0 mismatches, 0 timeouts |
| Generated plain, seed 6, 1,000 worlds, 7 modes | 7,000 compared, 0 mismatches, 0 timeouts |
| Versions.tla against both Resolver jars | 8,816 checks, 0 mismatches |
| Certificate.tla | 38 fixtures and 497 of 500 layered worlds certified, none refuted |
| Mutations | 3 of the collector, 24 of Resolver.tla by fixtures and 4 by the certificate, all detected |
| checks/matrix.sh, the original 16 fixtures | 112 compared, all passed |

compare.py: all eight configurations agree between TLC and everystate.
Predictions agree too, on all fixtures and the first 100 worlds of each
generated run. everystate was faster on state spaces of up to 1,200 states
(0.1 s against 4 s) and slower where each state evaluates the whole
resolution: 69 to 140 s against 30 s on MC_pipeline_conflicts, and 63 s against 11 s
for 200 rich worlds.

A timing-dependent comparison is one where the model gives more than one
result, and Maven gave one of them. Only the result is compared there, not
the collected graph. All other comparisons cover both.

corpus/regressions.json holds cases without a hand-derived expectation. They
are compared between model and Maven only.

## Priority 2: scopes, system files and cycles, 2026-12-24

Sources: maven-resolver-impl and maven-resolver-util 1.9.27 and 2.0.27,
maven-core and maven-resolver-provider 3.9.16 and 3.10.3 source jars, SHA-1
checked against Maven Central. Session flags: aether.dependencyCollector.impl
and aether.dependencyCollector.bf.skipper as listed. Bounds: one group, jars
only, fixed versions, managed entries of the project only.

| Rule | Source | Fixtures |
|---|---|---|
| A managed scope is final | ConflictResolver.State.deriveScope, MANAGED_SCOPE | managed-compile-below-test, managed-version-below-test, managed-provided-below-compile |
| A local path makes a leaf and must be a file | isLackingDescriptor, DefaultArtifactResolver | system-file-present, system-file-missing, managed-system-* |
| Management moves a dependency into and out of system scope | ClassicDependencyManager.manageDependency | managed-system-transitive, system-managed-back-to-compile |
| system is final for a winner and ignored otherwise | JavaScopeSelector | system-wins-tie, system-loses-tie |
| Losers go before their children are mediated | ConflictResolver.removeLosers | losing-parent-does-not-widen, surviving-parent-widens |
| Order of cyclic conflict ids | ConflictIdSorter | cycle-hides-wider-scope, cycle-id-without-winner and controls |
| Reuse of child lists | DataPool, DefaultDependencyCycle | cycle-child-list-shared, cycle-child-list-not-shared |
| Descriptor cache without local path | BfDependencyCollector.ParallelDescriptorResolver | system-hides-descriptor, descriptor-hides-system-file, system-below-loser-later |

### Corrected in the older model

MavenResolution.tla derived a managed scope from the parent. MC_pipeline
failed on a (runtime) → b with b managed to compile. State.deriveScope and
both Maven versions keep compile. MkChild and ScopeAt now follow that.

### Differences between versions and modes

- A cycle can remove an artifact from the compile classpath in 3.9.16 but not
  in 3.10.3, in default mode (cycle-hides-wider-scope).
- A losing POM can replace a repository jar by a system file in 3.10.3 but
  not in 3.9.16, in default mode (system-hides-descriptor).
- df and bf can disagree within one version (cycle-child-list-shared).

[UPSTREAM-DRAFTS.md](UPSTREAM-DRAFTS.md) has a draft for each. Nothing was reported.

### Expectations corrected after Maven contradicted them

- system-hides-descriptor first expected d-1.jar without x. The derivation had
  missed `d.setArtifact(descriptorResult.getArtifact())` in processDependency.
- cycle-id-without-winner first expected one result for all of 3.9.16. The
  derivation had ignored that the default skipper does not expand e:1.

### Results

| Check | Result |
|---|---|
| Fixtures, 27 on 7 modes | 189 compared, 0 mismatches, 0 timeouts |
| Generated, seeds 2 and 3, 1,500 worlds each on 7 modes | 21,000 compared, 0 mismatches, 0 timeouts |
| Mutations | 3 of the collector and 13 of Resolver.tla, all detected |
| MC_pipeline | 272 worlds, 656 distinct states, passed |
| MC_pipeline_conflicts | 3,456 worlds, 20,160 distinct states, passed |

compare.py ran eight configurations on TLC 2026.12.24.010009 and everystate
0.4.14 (npm, built from github.com/mattzcarey/everystate). Exit codes,
violated properties and state counts agreed on all of them. Predictions for
all worlds were also equal. One portability difference: everystate bundles
the community module SequencesExt, this TLC jar does not.

### Limits

- HashSet order in ConflictIdSorter was modelled as ascending ids. Priority 3
  replaced this by the bucket order of Java.
- Whether an artifact is optional in the result is not compared.
- A system dependency without a path fails in the model builder, see managed-system-without-path (priority 4).

## Reproduced model defect and fix

The original scenario ends at u. Add a compile edge u → x in that world
(`checks/Replay.tla`, WideGraphs). The exclusion of x under b does not apply here.

- The first path t (test) → u → x gives u and x test scope.
- The second path f (compile) → u (runtime) widens u to runtime.
- At a823772 the output widened only u. The model still reported x as test.
  Maven 3.9.9 returned x as runtime in its original three configurations.
- ScopeAt now derives each candidate scope through its retained parent's
  effective scope before choosing the widest. The direct dependency rule still
  applies. Both results now match. This corrects the model. There is no
  demonstrated upstream defect here.

For cyclic scope dependencies the recursion stops at a repeated GA and uses
the original path scope. CycleWide exercises that fallback with a back edge
o → u. More complex mutually widening cycles remain open.

## Validation matrix

The earlier baseline used Maven 3.9.9. The current matrix uses the two
distributions below. The archive SHA-512 values matched Maven Central.
The run used Java 21, ECJ 3.39.0 targeting Java 17 as the javac substitute
on a JRE-only host, and TLC 2026.12.16.022133 (v1.8.0).
Run the matrix command in README.md to reproduce with a JDK.

| Maven | Bundled Resolver | BF skipper values | Other collector | Comparisons |
|---|---|---|---|---|
| 3.9.16 | 1.9.27 | true, false | DF | 48 passed |
| 3.10.3 | 2.0.27 | versioned, versionless, false | DF | 64 passed |

Resolver 2.0.27 rejected the old boolean true setting with “Unknown skipper
mode”. Both named modes are tested explicitly. DefaultDependencyCollector
dispatches via aether.dependencyCollector.impl in both versions.

| Fixture pair | Observable |
|---|---|
| Replay / Wide | The original ten artifacts match. Adding x under u gives x runtime scope. |
| ExcludedFirst / OpenFirst | Both branches reach d:1. Putting b first excludes x on the winning path. Putting e first retains x. |
| VersionFirst / VersionReverse | d:1 wins under b and k disappears. Reversing the order selects d:2 under e and retains k. |
| TestToCompile / CompileToTest | A declared test edge stays filtered even when managed to compile. A compile edge managed to test resolves as d:2 with test scope. |
| DeepWide / CycleWide | Both x and its child o become runtime. Closing o → u preserves that outcome. |
| SystemFile / ProvidedFile | Only the external system jar is used for d in SystemFile. ProvidedFile resolves d and its child x with provided scope. Both omit these jars from runtime. |
| DirectOptional / NestedOptional | Direct optional d and its child x are present. The same optional edge under e leaves only e. |
| ProvidedFirst / RuntimeFirst | Reversing the declaration order changes d’s winning path. Both d and x keep runtime scope in either order. |

Each row in the distribution table counts all 16 fixtures across its collector
settings. All 112 comparisons passed. A separate negative test changed the
observer in a temporary copy to report a wrong system path. The comparison
rejected it and retained the exported world, Maven log and failing invocation.

For the management pair, inspect BfDependencyCollector in the tagged
maven-resolver-impl sources. In 1.9.27 the child loop calls filter on the
original dependency before replacing it with the managed one. In 2.0.27
the child selector runs before PremanagedDependency.create. These are
observations about selection, independent of when the managed record is built.

The observer compares MavenProject.getArtifacts() and Artifact.getDependencyTrail()
against TLC results and retained paths. It checks ordered jar names returned by
getCompileClasspathElements, getRuntimeClasspathElements and getTestClasspathElements
against declaration-path preorder with scope filters. Project output directories
are excluded. The order and classpath filters live in Python. Omitted nodes are
inferred from absence, so no Maven conflict reason is asserted.

## Model checks

| Configuration | Worlds | Distinct states | Result |
|---|---:|---:|---|
| MC_scenario | 1 | 15 | Safety, exact result and termination passed |
| MC_gotcha | 1 | 15 | Expected TLC exit 12 on HighestVersionWins |
| MC_reference | 256 | 1,186 | SameWinners, result shape, safety and termination passed |
| MC_conflicts | 3,456 | 20,160 | SameWinners, result shape, safety and termination passed |
| MC_scopes | 240 | 528 | SameWinners, ScopeAgreement, safety and termination passed |
| MC_exhaustive (2026-12-21) | 5,647,152 | 27,692,448 | Safety passed, 33,339,600 generated in 5m33s |

The 2026-12-21 run used seven workers, a 4 GiB maximum heap, ParallelGC and fingerprint polynomial 123. TLC estimated a collision probability of 5.3E-5 from actual fingerprints. The previous run used polynomial 90 and reported the same state counts on the earlier model. The generator excludes system scopes. MC_scopes checks those cases separately.

All passing TLC checks above drained their queues. The fast checks use
weak fairness for collection. The large safety run omits fairness, SameWinners
and result-scope checks. It only generates compile, nonoptional published edges
with at most one dependency per POM. Keep these results separate.

## Where a green run can mislead

- Sound and Complete share Children with collection. Reference.Walk instead
  reads raw declarations, cuts repeated GAs along a path and includes losing
  branches before mediation. Dropping k, reversing the root queue or treating provided as a leaf
  triggered SameWinners in three isolated tests. This detects those
  faults without relying on MatchesMaven, a handwritten expectation.
- SameWinners checks winners and declaration paths. It does not derive scopes
  independently or implement every Resolver transformation. Of this model's results only the
  sixteen replay fixtures have been compared with Maven. A green generated world is
  evidence about the two bounded algorithms.
- MavenResolution.tla assumes unique direct GAs, fixed versions, one jar type, flattened
  input and root management. It excludes Maven 4 model building, full artifact
  identity, ranges and transitive or managed system scope. See AGENTS.md for remaining work.
