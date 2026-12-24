# P4c: more effective-input fixtures

2026-12-24. Maven 3.9.16 with Resolver 1.9.27 (3 collector modes) and Maven 3.10.3 with Resolver 2.0.27 (4 modes),
OpenJDK 21.0.13.1, 2 cores. 26 fixtures were added to `corpus/effective-inputs.json`. Their expectations were derived
from the source jars and pushed in 2a83900 before the model or Maven ran on them. For maven-model 3.9.16 there was no
source jar, so `ModelMerger` was read as bytecode. No file under `checks/` and no expectation was changed.

## Coverage before

| Case | Before | Added |
|---|---|---|
| Three-level parent chain | none, only one level | 5 |
| Profile of a parent with `-P` | only default and `-D` activation, `-P` in the project itself | 4 |
| `project.parent.version` | none | 4 |
| Duplicate inside a profile | none | 4 |
| BOM whose management comes from its parent | none | 3 |
| Exclusions from management | only together with own exclusions, `exclusions-from-both` | 6 |
| Reactor sibling | covered by `reactor-module-beats-repository` and `reactor-other-version` | 0, skipped |

## First run

Commit 2a83900, 08:54 UTC, `python3 checks/corpus.py --only <the 26 names>`: 182 comparisons, **54 mismatches**, exit 1.

| | Result |
|---|---|
| Expectation against model | 26 of 26 agree, on TLC and everystate |
| Maven 3.10.3, 4 modes | 26 of 26 agree in each |
| Maven 3.9.16, 3 modes | 8 of 26 agree in each, 18 were not observed |

All 54 have one cause, an error in a fixture. In `duplicate-management-in-profile`, x had a version only with `-P one`.
`corpus.py` puts all worlds of a distribution into one reactor and selects them with `-pl`. Maven builds the model of
every module first (`DefaultGraphBuilder.build` calls `getProjectsForMavenReactor` before `trimSelectedProjects`). Runs
without `-P one` therefore stopped at "'dependencies.dependency.version' for w16:x:jar is missing", and the harness
reported `model-error` for the 18 fixtures in them. The fixture itself agreed with Maven in its own `-P one` run.
On 3.10.3 its duplicate is an error, so it runs alone and stopped nothing.

## Later runs

| Run | Result |
|---|---|
| Commit 2a83900 without that fixture, 08:56 UTC. First real observation of the 18 on 3.9.16. | 175 comparisons, 0 mismatches |
| Commit 2f32889, whole corpus, 08:57 UTC, 5 min 13 s | 146 worlds, 1022 comparisons, 0 mismatches, 0 timeouts, 3 timing-dependent (`range-answer-race`, as before) |

2f32889 gives the project its own managed x:3, so that its POM is valid without the profile. The expected x:2 stayed.

## Wrong predictions

No expected classpath or status was wrong. Wrong was the assumption that a fixture cannot affect others in the reactor.

The harness compares only the status of a model error (V5.md, #1). The messages in the logs of the first run were
therefore read by hand. They name the predicted cause for all five fixtures that expect an error:

| Fixture | Message |
|---|---|
| `grandparent-missing` | Non-resolvable parent POM for p:1 |
| `parent-version-without-parent` | must be a valid version but is '${project.parent.version}' |
| `duplicate-in-profile`, `duplicate-in-inactive-profile`, `duplicate-management-in-profile` (3.10.3) | must be unique |

## Open

- `corpus.py` should run a world alone if its POM is invalid without its own `-P` or `-D`. Until then such a
  fixture hides the results of the others. Generated worlds of kind `raw` may be affected too, which was not checked.
- Not covered: `-P` for a parent in the same reactor, `-P` for a profile of an imported BOM, parent version ranges.
- No mutation was added for the new fixtures, and `checks/mutations.py` was not run.
