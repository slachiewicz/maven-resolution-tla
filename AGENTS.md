# Completing the Maven resolution models

Start with README.md and FINDINGS.md. The target is a bounded, versioned
account of Maven project dependency resolution from raw POMs to classpaths.
Track plugin resolution, transport failures and concurrent repository writes
separately. Declare any remaining exclusions when reporting coverage.

## Working loop

1. Pick the first unfinished item below. Record the Maven and Resolver tags,
   actual session flags, source class and method, input bounds, expected
   observable and a fixture name in FINDINGS.md. Keep version differences
   explicit. Preserve the existing baseline.
2. Write a small failing example and a nearby passing control. Establish the
   expected behavior independently from source, a documented rule or an
   integration test. Keep reference operators independent of the production
   helper under test. Mutate the rule and confirm that a check detects it.
3. Run `MAVEN_HOME=/path/to/apache-maven-3.9.9 python3 checks/check.py` with
   tla2tools.jar at the root. The exporter assumes one world per invocation.
   Use separate files or deterministic case IDs for batches. Keep generated
   jars, local repos, states and traces out of git.
4. For collection changes run the large command in README.md. Record the
   exact config, tool versions, initial and distinct states, queue remaining,
   violations, timeouts and skipped checks. Check temporal claims with fair
   Spec. Keep the intentional failure specific to HighestVersionWins.
5. Update the evidence and queue after each tested change. Never turn a
   mismatch into a pass by copying observed output into the expected set.

## Work queue in dependency order

| Priority | Deliverable | Acceptance check |
|---|---|---|
| 1 | Independent bounded path enumeration and DF plus conflict transformation. Start with two branches to the same GAV, one excluding a child, then reverse root order. Add a losing version with a unique child. | Compare winner paths, versions, scopes and omissions against BF with skipper on/off and DF. Detect an intentionally dropped edge and reversed tie. |
| 2 | Scope and selector matrix around JavaScopeDeriver, JavaScopeSelector and the collector delegate. Cover managed test → compile and reverse, optionality, provided, system, widening across two levels and cyclic conflicts. | Check compile, runtime and test classpaths with order. Replace or justify ScopeAt's repeated-GA fallback with a minimal cyclic replay. |
| 3 | Split conflict identity from version. Add extension, classifier, type mapping, wildcard exclusions, relocations and cycles. Model range constraints, ordering, metadata and unsatisfiable intersections separately. | Same GA with distinct classifiers survives. Contradictions produce a checked failure. Use pinned local metadata for ranges and snapshots. |
| 4 | Model Maven effective inputs independently of Resolver. Cover parent inheritance, properties, profiles, BOM order, duplicate declarations, reactor workspace and model-building errors. | Compare raw fixtures with Maven's effective model before passing declarations to collection. Include conflicting imports and reversed order. |
| 5 | Compare classic and transitive management, managed exclusions and intermediate overrides. Pin Maven 4 with its bundled Resolver 2 and a standalone Resolver harness alongside Maven 3. | Replay identical fixtures for each supported pair. Attribute differences to effective inputs, session configuration, collection or transformation. |
| 6 | Automate fast checks on changes and partition large runs by deterministic world IDs. Store versioned coverage and minimized regressions. | Reconcile shard counts and verify no overlaps. Report unknown, excluded and timed-out cases separately. |

## From discrepancy to fix

Minimize POMs while retaining the divergent observable. Keep the original and
reduced world, command, expected and actual output, and version matrix. First
rule out fixture translation, unsupported semantics and configuration drift.
Reproduce against the relevant upstream branch and identify the first
divergent stage. Put a failing Resolver unit test or Maven integration test
beside the responsible code, apply the smallest fix, then rerun the focused
test, adjacent suite and differential corpus. Report an upstream issue only
with independent evidence and authorization. A bounded pass supports only its
listed domains and observables.
