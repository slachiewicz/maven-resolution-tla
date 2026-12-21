# Resolution audit, 2026-12-21

See [METHODOLOGY.md](METHODOLOGY.md) for the comparison rules and how to interpret failures.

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
  independently or implement every Resolver transformation. Only the sixteen
  replay fixtures have been compared with Maven. A green generated world is
  evidence about the two bounded algorithms.
- The model assumes unique direct GAs, fixed versions, one jar type, flattened
  input and root management. It excludes Maven 4 model building, full artifact
  identity, ranges and transitive or managed system scope. See AGENTS.md for remaining work.
