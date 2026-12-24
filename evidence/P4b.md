# P4b: two model gaps and the effective model of descriptors

2026-12-24, Maven 3.9.16 / Resolver 1.9.27 and Maven 3.10.3 / Resolver 2.0.27, TLC and everystate, 2 cores.

## Gaps of P4a

The fixtures were pushed in 95377ee, before the model or Maven ran on them. P4a had already reported Maven's result for
a missing parent and for an invalid module, so those are not blind. The others follow from the sources only. The model
failed 10 of the 14. Maven agrees with all of them. The first run could only show which modules were invalid, their
causes were compared once the harness read them (cc1519d).

| Gap | Commit | Source | Fixtures |
|---|---|---|---|
| A missing parent ends the first phase. Imports and the validation of the effective model are not reached. Duplicates found in raw models before stay. In a BOM it ends only the BOM. | 0493a65 | `DefaultModelBuilder.readParentExternally`, `build`, `importDependencyManagement` | parent-missing-hides-invalid, parent-missing-hides-import, parent-missing-after-duplicate, import-parent-missing, import-parent-missing-hides-nested |
| An error in any module fails the build | cc1519d | `DefaultProjectBuilder.build` | reactor-sibling-*, reactor-two-siblings-invalid, reactor-app-and-sibling-invalid |
| Only the first child gets the raw problems of a parent in the reactor | cc1519d | `DefaultModelBuilder.readParent`, `ModelCacheTag.RAW` | reactor-parent-read-once |
| An import does not find a module that failed the first phase | cc1519d | `DefaultProjectBuilder.populateReactorModelPool`, `ProjectModelResolver.resolveModel` | reactor-bom-with-missing-parent, reactor-bom-with-missing-parent-lost |

The status names the project's own causes, or else those of the modules, as in `model-error/invalid in g:s:1`. The
causes of the modules are also compared on their own. No existing expectation changed.

## Descriptors

Since 571eda5 the observer calls `RepositorySystem.readArtifactDescriptor` for every POM of a world, reached or not. An
`ArtifactDescriptorReaderDelegate` in the session configuration receives the effective model. Compared are:

- the result: ok, invalid and ignored, broken, or moved to a first target
- dependencies and management in order, with raw type and classifier, version, scope, system path, exclusions and optional

optional is new for the project's own model too. Failed and timing-dependent worlds are included, model errors are not.

| Probe | Before (cc1519d) | After |
|---|---|---|
| Maven reads `y:1 scope=runtime` in the POM of `p:1`, which no path reaches. The model has compile. | 2 compared, 0 mismatches | 2 compared, 2 mismatches |

`checks/mutations.py` has seven new harness faults for this, with a passing control each: another version, optional, a
dependency of another world, a POM that was not read, invalid instead of ok, moved instead of ok, and no descriptors in
a timing-dependent world.

### Mismatch found and explained

`corpus.py --modes default --generated 150 --seed 1 --kind raw` at 571eda5: 45 descriptors differ in 9 worlds, all on
3.9.16. Classpaths agreed, because the management of the project hid the difference.

`importDependencyManagement` keeps the management of a BOM in the cache of the session. In 3.9.16 projects and descriptors
use the same tag, so a descriptor gets the BOM as it was built for a project, where -D beats the properties of the BOM.
3.10.3 has a separate tag, `IMPORT_WITH_LOCATIONS`, for projects. The rule was taken from the sources, and five fixtures
(bom-cached-*) were pushed in d441b44 and 5835ad2 before Maven ran on them. Maven agreed. The model follows in 99fea32.

In bom-cached-by-module the classpath of a project on 3.9.16 depends on what another module imports: with -Dv=2 it gets
x:2 if a sibling imports the BOM, and x:1 if not. 3.10.3 gives x:1 in both cases.

## Results at 99fea32

| Command | Result |
|---|---|
| `sh checks/verify.sh fast` | exit 0 in 11 min 19 s. 8 of 8 configurations agree. 65 model faults detected, 4 refuted, 25 harness faults reported. 8,816 version checks. Corpus 330 compared, generated 600 plain, 300 rich, 300 layered, 300 raw. 0 mismatches, 0 timeouts. |
| `python3 checks/corpus.py` | exit 0 in 8 min 28 s. 165 worlds, 7 modes, 1155 compared, 0 mismatches, 0 timeouts, 3 timing-dependent (`range-answer-race`). |
| `python3 checks/corpus.py --modes default --generated 300 --seed 200 --kind raw` | exit 0, 600 compared, 0 mismatches, 0 timeouts |
| `python3 checks/check.py` | exit 0 on both, 48 and 64 replays. It shares Observe.java and plugin.xml. |

Not run: `verify.sh full`. Generated worlds were compared in the default modes only.

## Mismatches found, not fixed

Scratch worlds, all 7 modes, the same difference in each. No fixture was added.

| Minimal world | Model | Maven | Reason |
|---|---|---|---|
| `"managed": ["m:1 type=pom scope=import"], "poms": {"m:1": {"managed": ["x:1"], "deps": ["y"]}}, "direct": ["x"]` | ok | invalid | The BOM is built as a full model, and `validateEffectiveModel` rejects its own dependency without version. Effective.tla does not validate BOMs. |
| The same BOM imported by the published `a:1` | a:1 with x | a:1 invalid, no dependencies | Same. |
| The same BOM as a reactor module, or with the invalid dependency in its parent `p:1` in the reactor | invalid in the module only | invalid in the project too | Same. |
| `"modules": {"s:1": {"moved": "g:t:1", "deps": ["x:1"]}}, "poms": {"t:1": ["y:1"]}, "direct": ["s:1"]` | t:1, y:1 | s:1, x:1 | `DefaultArtifactDescriptorReader.loadPom` returns the model of a reactor module before it looks for a relocation. |

## Two unreadable descriptors: no fixture

The last world of P4a stays without a fixture. If the descriptors of two direct dependencies are both broken, 3.9.16
`bf/true` sometimes reports only one of them (8 of 80 fresh processes in P4a). The model predicts both. The build fails
either way, but the comparison of the causes would be flaky. This was not measured again.

## Limits

- Expectations of fixtures state classpaths and causes. Descriptors are compared between model and Maven only.
- For a relocated POM only the first target is compared, not its own declarations.
- The descriptors are read again after the resolution of the project, in the same session. What the collector itself
  read is not recorded.
- The published POM of a module without one in `poms` is an empty stub that the harness writes.
