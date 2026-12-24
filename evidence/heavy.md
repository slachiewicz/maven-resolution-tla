# Heavy verification runs

Independent rerun from a fresh clone, on 2 cores and 7 GB. Nothing in the
models, checkers or expectations was changed. Each section names the commit
it tested and a hash of the inputs at that commit
(`git ls-files -s '*.tla' '*.cfg' checks corpus | sha1sum`). Wall times
exclude the wait for a lock shared with other work on the machine.

| Tool | Version |
|---|---|
| TLC | tla2tools.jar, sha256 146093074e502bcb04763af8c32bb70d29f7ce7bc1a0f1107b139725385dcf89, Version 2026.12.24.010009 |
| everystate | 0.4.14, native linux-x64, sha256 8f61283457f97336026e78f0c7fa16a513eb1d9dbf999cbafa00d582f5fd1ece |
| Maven | 3.9.16 (2bdd9fddda4b155ebf8000e807eb73fd829a51d5) with Resolver 1.9.27; 3.10.3 (4234abdc589185140e07bdddc1df8641e20288df) with Resolver 2.0.27 |
| Java, Python | OpenJDK 21.0.13.1+2-1-24.04.1-Ubuntu, 3.13.18 |

Environment for all commands: `TLA_JAR`, `EVERYSTATE`, `MAVEN_3_9` and
`MAVEN_3_10` point at these tools. `REPLAY_CASE` is unset.

`corpus.py` counts a comparison even if both sides only report the same
failure. The counts below separate them:

- Full: Maven and the model both resolve. Effective dependencies and
  management, collected graph, artifacts and the three classpaths are compared.
- Result-only: both resolve, but the model allows several results (TIMING).
  Only artifacts and classpaths must match one of them.
- Status-only: both fail with the same status. Nothing else is compared.

The separation comes from this wrapper, which runs `corpus.main()` unchanged.
It is called `count.py` below and is run from the repository root.

```python
"""Runs checks/corpus.py unchanged and counts what each comparison covered.
Full: both sides ok, so effective model, graph, artifacts and classpaths are compared.
Result-only: both ok but timing-dependent, so artifacts and classpaths may be all that counts.
Status-only: both report the same failure, and nothing else is compared."""
import collections, os, sys
sys.path.insert(0, os.path.join(os.getcwd(), "checks"))
import corpus
first, runs = [], []
predict, observe = corpus.predict, corpus.observe
def p(*a, **k):
    r = predict(*a, **k); first.append(r); return r
def o(base, home, mode, worlds, alone=()):
    r = observe(base, home, mode, worlds, alone)
    runs.append((next(v for v, x in corpus.VERSIONS.items() if x[0] == home), mode, r)); return r
corpus.predict, corpus.observe = p, o
code = 0
try: corpus.main()
except SystemExit as e: code = e.code
total, status = collections.Counter(), collections.Counter()
for version, mode, seen in runs:
    for model, s in zip(first[0], seen):
        ms = [corpus.normalize(model[version, mode, t]) for t in corpus.TIMINGS]
        timing = any(m != ms[0] for m in ms)
        if s["status"] == "timeout": kind = "timeout"
        elif all(m["status"] != s["status"] for m in ms): kind = "status differs"
        elif s["status"] != "ok": kind = "status-only"
        else: kind = "result-only (timing)" if timing else "full"
        total[kind] += 1; status[s["status"]] += 1
print("COVERAGE", dict(total)); print("STATUSES", dict(status))
print("EXIT", int(code or 0)); sys.exit(code)
```

## 1. Baseline

| Check | Result |
|---|---|
| compare.py | 8 of 8 configurations agree between TLC and everystate, with the expected exit codes |
| mutations.py | 48 of 48 detected by an invariant or a fixture, 4 of 4 refuted by the certificate |
| versions.py | 8,816 checks against both Resolver jars, 0 mismatches |
| corpus.py, 120 fixtures on 7 modes | 840 comparisons: 730 full, 3 result-only, 107 status-only; 0 mismatches, 0 timeouts |

118 of the 120 fixtures have a hand-derived expectation.

### Bounded configurations

Commit `0ffcee8206e4b3f4602a3ce9ee261dcb607f8ff3`, inputs `af0b6724733d801101a735906f12d846fd9f52c5`.

```
$ python3 checks/compare.py
MC_scenario: exit 0 (expected 0), generated/distinct/queue (16, 15, 0), TLC 1.3s, everystate 0.02s, agree
MC_gotcha: exit 12 (expected 12), generated/distinct/queue (15, 15, 0), TLC 0.7s, everystate 0.01s, agree
MC_small: exit 0 (expected 0), generated/distinct/queue (1442, 1186, 0), TLC 1.8s, everystate 0.03s, agree
MC_reference: exit 0 (expected 0), generated/distinct/queue (1442, 1186, 0), TLC 2.1s, everystate 0.03s, agree
MC_conflicts: exit 0 (expected 0), generated/distinct/queue (23616, 20160, 0), TLC 6.0s, everystate 0.67s, agree
MC_scopes: exit 0 (expected 0), generated/distinct/queue (768, 528, 0), TLC 1.6s, everystate 0.02s, agree
MC_pipeline: exit 0 (expected 0), generated/distinct/queue (928, 656, 0), TLC 2.5s, everystate 1.76s, agree
MC_pipeline_conflicts: exit 0 (expected 0), generated/distinct/queue (23616, 20160, 0), TLC 21.0s, everystate 188.36s, agree
WALL 227s EXIT_CODE 0
```

### Mutations

Commit `0ffcee8206e4b3f4602a3ce9ee261dcb607f8ff3`, inputs `af0b6724733d801101a735906f12d846fd9f52c5`.

```
$ python3 checks/mutations.py
Detected dropped child
Detected reversed root order
Detected provided treated as a leaf
Detected managed scope derived from the parent in Resolver.tla by managed-compile-below-test
Detected managed scope keeps the local path in Resolver.tla by system-managed-back-to-compile
Detected management applied to direct dependencies in Resolver.tla by managed-scope-leaves-direct-alone
Detected missing system file accepted in Resolver.tla by system-file-missing
Detected system dependency expanded in Resolver.tla by system-file-present
Detected lost local path allows expansion in Resolver.tla by descriptor-hides-system-file
Detected system scope not final for the winner in Resolver.tla by system-wins-tie
Detected losers still contribute scopes in Resolver.tla by losing-parent-does-not-widen
Detected 2.0.27 sorts cycles like 1.9.27 in Resolver.tla by cycle-hides-wider-scope
Detected id without winner drops its nodes in Resolver.tla by cycle-id-without-winner
Detected df never reuses a child list in Resolver.tla by cycle-child-list-shared
Detected descriptors cached with the local path in Resolver.tla by system-hides-descriptor
Detected versioned skips other versions in Resolver.tla by system-hides-descriptor
Detected classifier left out of the identity in Resolver.tla by classifiers-coexist
Detected test-jar without its classifier in Resolver.tla by type-and-classifier-same-id
Detected war expanded in Resolver.tla by war-is-opaque
Detected wildcard exclusion taken literally in Resolver.tla by exclude-everything
Detected lowest version of a range wins in Resolver.tla by range-takes-highest
Detected range is only a preference in Resolver.tla by contradicting-constraints
Detected ranges not exempt from the version skipper in Resolver.tla by range-winner-loses-children
Detected range answers only for itself in Resolver.tla by range-leaks-into-plain-version
Detected selector not run after a relocation in Resolver.tla by exclusion-of-relocation-target
Detected conflict groups not merged in Resolver.tla by relocation-joins-conflict-groups
Detected 1.9.27 continues after a relocated version in Resolver.tla by range-with-relocated-version
Detected parent wins over child in Effective.tla by child-replaces-inherited
Detected first duplicate wins in Effective.tla by duplicate-in-descriptor
Detected duplicates allowed in 3.10.3 in Effective.tla by duplicate-last-wins
Detected external parents checked strictly in Effective.tla by duplicate-in-external-parent
Detected parent properties win in Effective.tla by child-property-in-parent-expression
Detected command line after the POM in Effective.tla by command-line-beats-pom
Detected command line first in descriptors in Effective.tla by command-line-after-descriptor
Detected 3.10.3 fills descriptors from the command line in Effective.tla by command-line-fills-descriptor
Detected no name is safe in Effective.tla by revision-fills-descriptor
Detected later import wins in Effective.tla by import-first-wins
Detected import wins over own in Effective.tla by own-management-beats-import
Detected import never rebuilds the list in Effective.tla by duplicate-management-with-import
Detected import cycle ignored in Effective.tla by import-cycle
Detected managed scope not filled in in Effective.tla by management-fills-scope
Detected managed scope overrides in Effective.tla by management-keeps-scope
Detected missing version accepted in Effective.tla by version-missing
Detected system path not checked in Effective.tla by managed-path-on-compile
Detected default profiles always active in Effective.tla by default-profile-displaced
Detected profile is the weaker source in Effective.tla by profile-replaces-dependency
Detected profile ids reach descriptors in Effective.tla by profile-id-does-not-reach-descriptor
Detected repository wins over the reactor in Effective.tla by import-of-reactor-module
Refuted later declaration wins a tie (3 fixtures)
Refuted deepest candidate wins (10 fixtures)
Refuted classifier left out of the identity (9 fixtures)
Refuted range is only a preference (4 fixtures)
WALL 62s EXIT_CODE 0
```

### Versions

Commit `0ffcee8206e4b3f4602a3ce9ee261dcb607f8ff3`, inputs `af0b6724733d801101a735906f12d846fd9f52c5`.

```
$ python3 checks/versions.py
Resolver of Maven 3.9.16: 3364 orderings and 1044 memberships, 0 mismatches
Resolver of Maven 3.10.3: 3364 orderings and 1044 memberships, 0 mismatches
WALL 3s EXIT_CODE 0
```

### Fixtures

Commit `0ffcee8206e4b3f4602a3ce9ee261dcb607f8ff3`, inputs `af0b6724733d801101a735906f12d846fd9f52c5`.

```
$ python3 count.py    # checks/corpus.py
120 worlds predicted by TLC, 120 of them also by everystate
Reference: 80 certified, 0 refuted, 40 not covered
118 hand-derived expectations checked against the model
Maven 3.9.16 bf/true: 120 worlds, 0 differ
Maven 3.9.16 bf/false: 120 worlds, 0 differ
Maven 3.9.16 df/false: 120 worlds, 0 differ
Maven 3.10.3 bf/versioned: 120 worlds, 0 differ
Maven 3.10.3 bf/versionless: 120 worlds, 0 differ
Maven 3.10.3 bf/false: 120 worlds, 0 differ
Maven 3.10.3 df/false: 120 worlds, 0 differ
Compared 840, timing-dependent 3, timeouts 0, mismatches 0
TIMING range-answer-race 3.9.16 bf/false
TIMING range-answer-race 3.10.3 bf/versioned
TIMING range-answer-race 3.10.3 bf/false
COVERAGE {'full': 730, 'status-only': 107, 'result-only (timing)': 3}
STATUSES {'ok': 733, 'model-error': 65, 'bad-descriptor': 7, 'no-version': 7, 'version-conflict': 7, 'unresolved': 14, 'missing': 4, 'endless': 3}
EXIT 0
WALL 245s EXIT_CODE 0
```

## 2. Held-out generated worlds

Seeds that no earlier result in FINDINGS.md or verify.sh uses. All seven modes.

### plain, seed 101, 300 worlds

Commit `6e274aa68035283e6cb9a8ef51950a573f753eb8`, inputs `af0b6724733d801101a735906f12d846fd9f52c5`.

```
$ python3 count.py --generated 300 --seed 101 --kind plain
300 worlds predicted by TLC, 100 of them also by everystate
Reference: 96 certified, 0 refuted, 204 not covered
Maven 3.9.16 bf/true: 300 worlds, 0 differ
Maven 3.9.16 bf/false: 300 worlds, 0 differ
Maven 3.9.16 df/false: 300 worlds, 0 differ
Maven 3.10.3 bf/versioned: 300 worlds, 0 differ
Maven 3.10.3 bf/versionless: 300 worlds, 0 differ
Maven 3.10.3 bf/false: 300 worlds, 0 differ
Maven 3.10.3 df/false: 300 worlds, 0 differ
Compared 2100, timing-dependent 0, timeouts 0, mismatches 0
COVERAGE {'full': 2100}
STATUSES {'ok': 2100}
EXIT 0
WALL 46s EXIT_CODE 0
```

### rich, seed 101, 200 worlds

Commit `491e0fafcaa2c24d74276dd52fa59a0fdda13de0`, inputs `af0b6724733d801101a735906f12d846fd9f52c5`.

```
$ python3 count.py --generated 200 --seed 101 --kind rich
200 worlds predicted by TLC, 100 of them also by everystate
Reference: 18 certified, 0 refuted, 182 not covered
Maven 3.9.16 bf/true: 200 worlds, 0 differ
Maven 3.9.16 bf/false: 200 worlds, 0 differ
Maven 3.9.16 df/false: 200 worlds, 0 differ
Maven 3.10.3 bf/versioned: 200 worlds, 0 differ
Maven 3.10.3 bf/versionless: 200 worlds, 0 differ
Maven 3.10.3 bf/false: 200 worlds, 0 differ
Maven 3.10.3 df/false: 200 worlds, 0 differ
Compared 1400, timing-dependent 0, timeouts 0, mismatches 0
COVERAGE {'full': 1386, 'status-only': 14}
STATUSES {'ok': 1386, 'version-conflict': 14}
EXIT 0
WALL 66s EXIT_CODE 0
```

### rich, seed 102, 200 worlds

Commit `e8fa3a49e519d3ec8d86e0c3f505f71b2d1e3936`, inputs `af0b6724733d801101a735906f12d846fd9f52c5`.

```
$ python3 count.py --generated 200 --seed 102 --kind rich
200 worlds predicted by TLC, 100 of them also by everystate
Reference: 20 certified, 0 refuted, 180 not covered
Maven 3.9.16 bf/true: 200 worlds, 0 differ
Maven 3.9.16 bf/false: 200 worlds, 0 differ
Maven 3.9.16 df/false: 200 worlds, 0 differ
Maven 3.10.3 bf/versioned: 200 worlds, 0 differ
Maven 3.10.3 bf/versionless: 200 worlds, 0 differ
Maven 3.10.3 bf/false: 200 worlds, 0 differ
Maven 3.10.3 df/false: 200 worlds, 0 differ
Compared 1400, timing-dependent 0, timeouts 0, mismatches 0
COVERAGE {'full': 1389, 'status-only': 11}
STATUSES {'ok': 1389, 'version-conflict': 11}
EXIT 0
WALL 61s EXIT_CODE 0
```

### rich, seed 103, 200 worlds

Commit `8ab146501ad8d6cb4add5006a3c26726cef73b63`, inputs `af0b6724733d801101a735906f12d846fd9f52c5`.

```
$ python3 count.py --generated 200 --seed 103 --kind rich
200 worlds predicted by TLC, 100 of them also by everystate
Reference: 14 certified, 0 refuted, 186 not covered
Maven 3.9.16 bf/true: 200 worlds, 0 differ
Maven 3.9.16 bf/false: 200 worlds, 0 differ
Maven 3.9.16 df/false: 200 worlds, 0 differ
Maven 3.10.3 bf/versioned: 200 worlds, 0 differ
Maven 3.10.3 bf/versionless: 200 worlds, 0 differ
Maven 3.10.3 bf/false: 200 worlds, 0 differ
Maven 3.10.3 df/false: 200 worlds, 0 differ
Compared 1400, timing-dependent 0, timeouts 0, mismatches 0
COVERAGE {'full': 1386, 'status-only': 14}
STATUSES {'ok': 1386, 'version-conflict': 14}
EXIT 0
WALL 84s EXIT_CODE 0
```

### layered, seed 101, 300 worlds

Commit `d81ca9496df78e064071e633f3dcccc593751e9d`, inputs `af0b6724733d801101a735906f12d846fd9f52c5`.

```
$ python3 count.py --generated 300 --seed 101 --kind layered
300 worlds predicted by TLC, 100 of them also by everystate
Reference: 298 certified, 0 refuted, 2 not covered
Maven 3.9.16 bf/true: 300 worlds, 0 differ
Maven 3.9.16 bf/false: 300 worlds, 0 differ
Maven 3.9.16 df/false: 300 worlds, 0 differ
Maven 3.10.3 bf/versioned: 300 worlds, 0 differ
Maven 3.10.3 bf/versionless: 300 worlds, 0 differ
Maven 3.10.3 bf/false: 300 worlds, 0 differ
Maven 3.10.3 df/false: 300 worlds, 0 differ
Compared 2100, timing-dependent 0, timeouts 0, mismatches 0
COVERAGE {'full': 2086, 'status-only': 14}
STATUSES {'ok': 2086, 'version-conflict': 14}
EXIT 0
WALL 71s EXIT_CODE 0
```

### raw, seed 101, 200 worlds

Commit `f769c3b6e07ed8eab6032f45a2e84b319e7dc6a8`, inputs `af0b6724733d801101a735906f12d846fd9f52c5`.

```
$ python3 count.py --generated 200 --seed 101 --kind raw
200 worlds predicted by TLC, 100 of them also by everystate
Reference: 29 certified, 0 refuted, 171 not covered
Maven 3.9.16 bf/true: 200 worlds, 0 differ
Maven 3.9.16 bf/false: 200 worlds, 0 differ
Maven 3.9.16 df/false: 200 worlds, 0 differ
Maven 3.10.3 bf/versioned: 200 worlds, 0 differ
Maven 3.10.3 bf/versionless: 200 worlds, 0 differ
Maven 3.10.3 bf/false: 200 worlds, 0 differ
Maven 3.10.3 df/false: 200 worlds, 0 differ
Compared 1400, timing-dependent 0, timeouts 0, mismatches 0
COVERAGE {'full': 1400}
STATUSES {'ok': 1400}
EXIT 0
WALL 115s EXIT_CODE 0
```

### raw, seed 102, 200 worlds

Commit `7ba4ee599b00c19b0dac78022c3cd75dfcb5ec01`, inputs `af0b6724733d801101a735906f12d846fd9f52c5`.

```
$ python3 count.py --generated 200 --seed 102 --kind raw
200 worlds predicted by TLC, 100 of them also by everystate
Reference: 19 certified, 0 refuted, 181 not covered
Maven 3.9.16 bf/true: 200 worlds, 0 differ
Maven 3.9.16 bf/false: 200 worlds, 0 differ
Maven 3.9.16 df/false: 200 worlds, 0 differ
Maven 3.10.3 bf/versioned: 200 worlds, 0 differ
Maven 3.10.3 bf/versionless: 200 worlds, 0 differ
Maven 3.10.3 bf/false: 200 worlds, 0 differ
Maven 3.10.3 df/false: 200 worlds, 0 differ
Compared 1400, timing-dependent 0, timeouts 0, mismatches 0
COVERAGE {'full': 1400}
STATUSES {'ok': 1400}
EXIT 0
WALL 105s EXIT_CODE 0
```
