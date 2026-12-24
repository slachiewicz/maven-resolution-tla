# P4a: fixes 1 to 5 of V5

2026-12-24, Maven 3.9.16 / Resolver 1.9.27 and Maven 3.10.3 / Resolver 2.0.27, TLC and everystate, 2 cores.
"Before" is commit 47d69c6. Each probe changes what Maven reads or prints, not the repository.

| Fix | Commit | Probe | Before | After |
|---|---|---|---|---|
| 1. Causes of model errors | 73fc40d | `artifactId` removed from the app POM of `import-missing`, `parent-missing`, `version-missing`, `import-cycle` | 8 compared, 0 mismatches | 8 mismatches |
| 1. Own cause only | 73fc40d | `import-missing` gets its BOM, and shares a reactor with the invalid `version-missing` | 4 compared, 0 mismatches | 2 mismatches, "none of its own, but w1:app:1" |
| 2. Failing artifact | b2a490e | `system-file-missing` misses `zzz` instead of `d` | 2 compared, 0 mismatches | 2 mismatches |
| 2. Model of a failed world | b2a490e | `system-file-missing` declares `a:9` instead of `a:1` | 2 compared, 0 mismatches | 2 mismatches |
| 3. Timing-dependent worlds | fd6a1ed | `-WRONG` appended to every effective version | `range-answer-race` on 3.10.3 passes | mismatch |
| 4. World id | 7298580 | group `w7` printed for `x` of world 0 | 2 compared, 0 mismatches | 4 mismatches |
| 5. Zero comparisons | 9fa4068 | `--generated 1 --only no-such-world` | compared 0, exit 0 | exit 1 |
| 5. Fewer than requested | 9fa4068 | `observe` loses the last of 2 worlds | compared 2, exit 0 | "compared 2 of 4", exit 1 |

`checks/mutations.py` holds the probes as 15 harness faults that need no Maven, each group with a passing control. It also
has three new faults for the causes that Resolver.tla exports.

## What changed in the comparison

- The status of a failure lists each cause, as in `model-error/duplicate` or `missing/g:x:jar:${ext}`. The fixtures
  state it. 16 model errors and 6 other failures were refined from the reason and the POMs of the fixture. No expected
  outcome changed. An expected failure without a cause or artifact is a mismatch, except `endless`.
- The model change is limited to exporting causes. Its reasons are in the commit: `Results.addException` and
  `collectDependencies` in DependencyCollectorDelegate, `ArtifactDescriptorException`, `filterVersions`,
  `NearestVersionSelector.newFailure`, `DefaultArtifactResolver.resolve` and `DefaultProjectDependenciesResolver.process`.
- Maven resolves a project before the first of its goals. The effective model of a failed world therefore comes from a
  second run with the goal `model`, which needs no resolution.
- For a timing-dependent world, a collected graph that matches no allowed one is printed on its TIMING line. It is not a
  mismatch. None was seen.

## Each expected model error has its own reason

Maven builds the model of every module before it applies `-pl`, so one invalid POM fails its whole reactor (2f32889).
Worlds with a predicted model error are left out of the shared reactor and run alone with `-f`. This is now checked: the
project, its POM path and every artifact in the message must belong to the world. A world that fails only because of
another one is reported as "none of its own".

The kept logs of the default modes were also searched for ids of other worlds. There were none, and each world had the
stated cause.

| Cause | 3.9.16 | 3.10.3 |
|---|---|---|
| duplicate | | duplicate-last-wins, duplicate-in-reactor-parent, duplicate-management-first-wins, duplicate-management-with-import, duplicate-in-profile, duplicate-in-inactive-profile, duplicate-management-in-profile |
| import | import-missing | same |
| import-cycle | import-cycle | same |
| parent | parent-missing, grandparent-missing | same |
| invalid | version-missing, expression-undefined, managed-system-without-path, managed-path-on-compile, parent-version-without-parent | same |
| Worlds | 9 | 16 |

## Results at 9fa4068

| Command | Result |
|---|---|
| `sh checks/verify.sh fast` | exit 0 in 12 min 49 s. Corpus 292 compared, generated 600 plain, 300 rich, 300 layered, 300 raw. 0 mismatches, 0 timeouts. |
| `python3 checks/corpus.py` | exit 0 in 6 min 29 s. 146 worlds, 7 modes, 1022 compared, 0 mismatches, 0 timeouts, 3 timing-dependent (`range-answer-race`). |
| `python3 checks/check.py` | exit 0 on both, 48 and 64 replays. It shares Observe.java and plugin.xml. |

Not run: `verify.sh full`, so generated worlds were compared in the default modes only.

## Mismatches found, not fixed

The corpus has no world with several causes. 15 scratch worlds with several failures were run in all 7 modes: 105
compared, 22 mismatches in 4 worlds. No fixture was added and the model was left as it is.

| Minimal world | Model | Maven | Reason |
|---|---|---|---|
| `"app": {"parent": "p:1"}, "absent": ["p:1"], "direct": ["x"]` | invalid, parent | parent, all modes | A missing parent is fatal. `DefaultModelBuilder.readParentExternally` throws in phase 1, and `importDependencyManagement` and `validateEffectiveModel` belong to phase 2. Effective.tla evaluates both phases. |
| The same with `"absent": ["p:1", "m:1"], "managed": ["m:1 type=pom scope=import"], "direct": ["a:1"]` | import, parent | parent, all modes | Same. |
| `"modules": {"p:1": ["x"]}, "direct": ["a:1"]` | ok | build fails, all modes | Predict.tla validates the app only. `DefaultProjectBuilder.build` builds every module. |
| `"poms": {"a:1": {"managed": ["m:1 type=pom scope=import"]}, "b:1": {"managed": ["m:1 type=pom scope=import"]}}, "absent": ["m:1"], "direct": ["a:1", "b:1"]` | a and b | sometimes only one, 3.9.16 `bf` | See below. |

In the last world Maven is not deterministic. In fresh processes 3.9.16 `bf/true` reported only one of the two failures
in 8 of 80 runs (4 times a, 4 times b). 3.9.16 `df/false` reported both in 30 of 30 and 3.10.3 `bf/versioned` in 60 of
60. In a warm process it did not occur in 150 observations per mode. The likely reason is that worker threads call
`Results.addException`, which is not synchronized in 1.9.27 and is in 2.0.27. The build fails either way. That this is
the cause was read, not proven. A fixture with two such failures would be flaky.

The other 11 worlds agree in all modes, among them a bad descriptor with an empty range, an empty range with a version
conflict, a relocation to a bad descriptor, and a missing system file with a missing artifact.

## Limits

- Errors of other modules are ignored if the app has its own.
- `invalid` covers version and systemPath messages, without the dependency they name.
- A version conflict is compared by artifact, not by its constraints. `endless` has no artifact.
- DIRTY lines and classpaths have no group, so they cannot show a foreign world (#6, #8 of V5).
