# Completing the Maven resolution models

Start with README.md, METHODOLOGY.md and FINDINGS.md. The target is a bounded, versioned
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
3. Run `sh checks/verify.sh fast` while working. Unset `REPLAY_CASE`. Run `sh checks/matrix.sh /opt/apache-maven-3.9.16 /opt/apache-maven-3.10.3` with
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
| 1 (bounded pass) | Reference.tla, SameWinners, root order and losing-child controls, two mutations. | Preserve both mutations and the four diamond fixtures. Extend the reference before adding new conflict identities. |
| 2 (bounded pass) | Scope and selector matrix, missing system files, managed and transitive system dependencies, cycles with competing scopes, and the collected graph before transformation. Resolver.tla, corpus/scopes-and-cycles.json. | Preserve the fixtures, the Resolver.tla mutations and MC_pipeline. |
| 3 (bounded pass) | Conflict identity with extension and classifier, types, wildcard exclusions, relocations, version order, ranges and metadata. Versions.tla, Certificate.tla, corpus/identity-ranges-relocations.json. | Preserve the fixtures, mutations, checks/versions.py and the certificate. Snapshots with timestamps and several repositories are open. |
| 4 (bounded pass) | Maven effective inputs independently of Resolver: parent inheritance, properties, profiles, BOM order, duplicate declarations, reactor workspace and model-building errors. Effective.tla, corpus/effective-inputs.json. | Preserve the fixtures, the Effective.tla and Predict.tla mutations and the comparison of descriptors. Generated worlds with modules and invalid POMs are open. |
| 5 (bounded pass, two expectations open) | Classic and transitive management, managed exclusions and intermediate overrides, on both pairs, and a standalone Resolver harness. checks/Harness.java, corpus/management.json. Maven 4 is excluded. | Decide on the two wrong expectations named in evidence/P5.md. Preserve the other fixtures, the manager mutations, the equal session settings and the attribution. |
| 6 (bounded pass) | Fast checks on changes, suites in shards by deterministic world IDs, versioned coverage and minimized regressions. checks/shards.py, checks/minimize.py, coverage/. | Preserve checks/test_shards.py and the separate outcomes. Do not lower the stored coverage without a reason in the evidence. |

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
