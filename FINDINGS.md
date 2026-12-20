# Findings and next steps

Status as of 2026-12-20. Checked with TLC 2026.12.16 (tla2tools.jar from the v1.8.0 release).

## Results

| Model | Result | Size |
|---|---|---|
| `MC_scenario` / `MC_scenario.cfg` | All invariants hold, `Termination` holds, result equals `Expected` | 15 states |
| `MC_scenario` / `MC_gotcha.cfg` | `HighestVersionWins` violated, as intended: `d:1` (depth 2) beats `d:2` (depth 3) | 15 states |
| `MC_exhaustive` / `MC_exhaustive.cfg` | All safety invariants hold | 5,647,152 worlds, 27.7M distinct states, 5 min on 2 cores |

The exhaustive run checks safety only. `Termination` was checked on the scenario only; in the exhaustive model it is implied by `Bounded` plus a finite queue, but not model-checked.

## What the checks establish

Within the bounds above, the breadth-first collector with a skipper produces a tree that:

- holds one version per groupId:artifactId;
- picks the nearest occurrence, with declaration order (depth-first pre-order) breaking ties at equal depth, so BFS order agrees with the classic depth-first collector plus `NearestVersionSelector`;
- ignores occurrences under a losing version;
- keeps every direct declaration as written;
- is sound (every node hangs off a retained parent through a selected declaration) and complete (every selected child of a winner was considered);
- honours exclusions on any ancestor, drops transitive optional, test and provided dependencies, and applies root `dependencyManagement` to every transitive node;
- terminates with cycles, expanding each artifact at most once.

## Modelling decisions to revisit

- Selectors (exclusion, optional, scope) run on the declared values before management, matching the order in `DefaultDependencyCollector`. Worth confirming against the Resolver 2.x sources.
- Scope widening (`EffectiveScope`) takes the widest scope over all occurrences, using path-derived scopes. Re-deriving the scopes of a widened winner's subtree is not modelled.
- Only root `dependencyManagement` is applied (`ClassicDependencyManager`-like). Management declared in depth-1 POMs and Maven 4's transitive management are not modelled.

## Next steps

1. Model management from intermediate POMs, and Maven 4's transitive dependency manager, as a switch, then diff the two resolutions.
2. Re-derive scopes below a widened winner and check whether any classpath changes.
3. Add `system` scope and version ranges (ranges need a version-selection step before collection).
4. Add a model that compares against a reference depth-first collector with a separate conflict-resolution pass, to make the BF = DF claim an explicit refinement check.
5. Cross-check `Expected` in `MC_scenario` against `mvn dependency:tree -Dverbose` on a generated test project.
