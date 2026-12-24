# P4e: failing BOMs, relocated modules, and the closing runs of priority 4

2026-12-24, Maven 3.9.16 / Resolver 1.9.27 and Maven 3.10.3 / Resolver 2.0.27, TLC and everystate, 2 cores.

## The two gaps of P4b

16 fixtures, pushed before the model or Maven ran on them. Maven's result for the four worlds in P4b was already known
from there, so four fixtures are not blind: import-bom-invalid, -in-descriptor, -in-reactor and
relocation-in-reactor-module. The model change is 73fd534.

| Rule | Source | Fixtures | Pushed in |
|---|---|---|---|
| A BOM is validated like any model, after its own imports and management, at the minimal level. Its errors go to the importer. | `DefaultModelBuilder.importDependencyManagement`, `build`, `DefaultModelValidator.validateEffectiveModel` | import-bom-invalid, -nested, -by-parent, -and-import-missing, -in-reactor, -in-descriptor. Controls: import-bom-manages-its-dependency, -dependency-managed-by-import, -unresolved-expression | 8951f77 |
| A module keeps its own dependencies, whatever relocation it declares. | `DefaultArtifactDescriptorReader.loadPom`, `ReactorReader.findModel` | relocation-in-reactor-module, -below, relocation-to-reactor-module. Control: relocation-beside-reactor-module | 8951f77 |
| A failing BOM manages nothing. | `importDependencyManagement` continues before `importMgmts.add` | import-bom-failing-manages-nothing, -beside-another, -beside-a-good-one | 116c0aa, b789adc |

The third rule is a further gap, found while reading the source. The model kept the management of a failing BOM, but
only if another import succeeded. The first two fixtures passed at once, since they do not have that. The commit message
of 116c0aa is wrong about this, b789adc corrects it. The third fixture failed in the model and agreed with Maven.

At 73fd534 all 16 agree in 7 modes: 112 compared, 0 mismatches. No expectation was changed after a run. Five new faults
in Effective.tla and three in Predict.tla are each detected by a fixture.

## CI: 502 mismatches at 8951f77

| Mismatches | Kind |
|---|---|
| 265 | Valid worlds that Maven never got to: "none of its own, but w100:app:1 w104:app:1 ..." |
| 189 | Expectation against the model, for the new fixtures |
| 48 | Model against Maven, for the new fixtures |

8951f77 had the fixtures without the model change. Maven builds the model of every module before `-pl` applies, so one
invalid POM fails the whole reactor. `corpus.py` ran a world alone only if the model predicted an error. The old model
predicted none for the invalid BOMs, so they stayed in the shared reactor and stopped it. P4c saw the same effect from a
POM that is invalid without its `-P`. 116c0aa and b789adc failed in CI for the same reason (502 and 525). 73fd534 and
3ecdd0d pass.

3ecdd0d changes the harness, no fixture and no expectation. Its message says 263 instead of 265. If Maven names an invalid world that was not predicted, the
world leaves the shared reactor, runs alone, and the batch runs again. It is still compared, so the wrong prediction
stays a mismatch, and a line in the output names it.

| Check | Result |
|---|---|
| Model of 8951f77 with the new harness: import-bom-invalid, import-first-wins, duplicate-in-profile and the P4c fixture as first written | Only import-bom-invalid differs. Before, import-first-wins differed too. |
| `check_isolation` in `mutations.py`, three batch layouts, without Maven | passes |

A world that ends in an unpredicted StackOverflowError can still stop a shared reactor.

## Results at 3ecdd0d

| Command | Result |
|---|---|
| `corpus.py --generated 300 --seed 11 --kind raw` | exit 0 in 2 min 52 s. 2,100 compared, 0 mismatches, 0 timeouts. 49 of 300 certified. |
| The same with `--seed 12` | exit 0 in 2 min 46 s. 2,100 compared, 0 mismatches, 0 timeouts. 45 certified. |
| The same with `--seed 13` | exit 0 in 2 min 33 s. 2,100 compared, 0 mismatches, 0 timeouts. 42 certified. |
| `corpus.py` | exit 0 in 10 min 32 s. 181 worlds, 7 modes, 1,267 compared, 0 mismatches, 0 timeouts, 3 timing-dependent (`range-answer-race`). 113 certified, none refuted. |
| `sh checks/verify.sh fast` | exit 0 in 13 min 10 s. 8 of 8 configurations agree. 73 model faults detected, 4 refuted, 26 lines of harness checks. Corpus 362 compared, generated 600 plain, 300 rich, 300 layered, 300 raw. 0 mismatches, 0 timeouts, 4 timing-dependent. |

Times include waiting for the lock. No world was withdrawn from a reactor in the raw and corpus runs.

## What the raw worlds do not show

The model predicts ok for all 900 projects and for all 12,600 descriptors of each Maven version, and Maven agrees. The
raw generator makes no modules, no missing POMs and no dependency without a version in a BOM. It therefore says nothing
about model errors, the reactor, or the rules above. These rest on the fixtures and the source.

## Not run, and left

- `verify.sh full` was not run. That leaves out matrix.sh, the larger generated runs of the other kinds in all modes, and
  MC_exhaustive. Of these only raw was run in all modes here. MC_exhaustive does not use Effective.tla.
- `check.py` was not run. Observe.java and plugin.xml, which it shares with corpus.py, did not change.
- Generated worlds with modules, missing POMs and invalid BOMs.
- Expressions that refer to each other, environment variables, activation by JDK, OS or file, parent version ranges, `-P`
  for a parent in the reactor, and a relocation through a user property (3.10.3).
- The limits listed in P4a.md and P4b.md.
