# Resolution audit, 2026-12-20

## Reproduced model defect and fix

The original scenario ends at u. Add a compile edge u → x in that world
(`checks/Replay.tla`, WideGraphs). The exclusion of x under b does not apply here.

- The first path t (test) → u → x gives u and x test scope.
- The second path f (compile) → u (runtime) widens u to runtime.
- At a823772 the output widened only u. The model still reported x as test.
  Maven 3.9.9 returned x as runtime in all three configurations below.
- ScopeAt now derives each candidate scope through its retained parent's
  effective scope before choosing the widest. The direct dependency rule still
  applies. Both results now match. This corrects the model. There is no
  demonstrated upstream defect here.

For cyclic scope dependencies the recursion stops at a repeated GA and uses
the original path scope. This is a provisional choice. The regression exercises
acyclic widening. A separate cyclic fixture must verify the fallback.

## Evidence

Run the offline command in README.md. TLC 2026.12.16.022133 (v1.8.0),
Java 21, Maven 3.9.9, Resolver 1.9.22. The audit used ECJ 3.39.0 targeting
Java 17 as the Java compiler because this runner had only a JRE.

| Check | Observed result |
|---|---|
| MC_scenario | 15 distinct states, safety, exact result and termination passed |
| MC_gotcha | TLC exit 12, HighestVersionWins violated as intended |
| MC_small | 256 initial worlds, 1,186 distinct states, safety, result shape and termination passed |
| Replay and Wide | 15 and 16 distinct states, exact result and termination passed |
| Maven BF skipper on/off and DF | 6/6 sorted artifact lists matched, 10 entries in Replay and 11 in Wide |
| MC_exhaustive | Historical run from a823772 reported 5,647,152 worlds and about 27.7M states. No rerun in this audit |

The harness uses MavenProject.getArtifacts() under test dependency resolution.
It maps each GA token to a jar in group fixture. It observes neither conflict
paths nor actual classpath order. MatchesMaven alone compares a handwritten
constant. The external check uses the exported model result and actual Maven
output on the same inputs.

## Where a green run can mislead

1. **Shared selection logic.** Sound and Complete both call Children. Dropping
   a valid declaration in Selected can make both checks pass. NearestWins
   ranges over visited occurrences. No independent full graph or DF algorithm
   establishes equivalence. DirectWins compares path and version only.
2. **Different coverage by configuration.** MC_exhaustive generates only
   compile, nonoptional published edges, at most one per POM. It never asserts
   Resolved or EffectiveScope. MCInit bypasses Graphs, so TypeOK would check a
   placeholder. MCSpec omits fairness. Bounded limits retained nodes, and alone
   cannot rule out infinite stuttering. MC_small uses the fair Spec with one
   version, three GAs and four root variants. It checks result shape, not the
   correct scope of each arbitrary graph.
3. **Collector fidelity.** The model skips every subsequent GA. Resolver
   [1.9.22 skipper](https://github.com/apache/maven-resolver/blob/maven-resolver-1.9.22/maven-resolver-impl/src/main/java/org/eclipse/aether/internal/impl/collect/bf/DependencyResolutionSkipper.java)
   distinguishes duplicates, conflicts and leftmost paths. Equal outputs for
   two graphs leave path-specific exclusions and subtree reuse unresolved.
4. **Boundary.** The inputs assume flattened effective declarations, unique
   direct GAs, fixed versions and one artifact type. The comparison covers
   one Maven distribution. Follow the [work queue](AGENTS.md) before extending
   any conclusion to Maven 4, Resolver 2 or arbitrary POMs.
