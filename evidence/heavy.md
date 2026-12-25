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

| Kind | Seed | Worlds | Full | Status-only | Timing | Mismatches | Timeouts | Certified worlds | Wall |
|---|---|---|---|---|---|---|---|---|---|
| plain | 101 | 300 | 2,100 | 0 | 0 | 0 | 0 | 96 | 46 s |
| rich | 101 | 200 | 1,386 | 14 | 0 | 0 | 0 | 18 | 66 s |
| rich | 102 | 200 | 1,389 | 11 | 0 | 0 | 0 | 20 | 61 s |
| rich | 103 | 200 | 1,386 | 14 | 0 | 0 | 0 | 14 | 84 s |
| layered | 101 | 300 | 2,086 | 14 | 0 | 0 | 0 | 298 | 71 s |
| raw | 101 | 200 | 1,400 | 0 | 0 | 0 | 0 | 29 | 115 s |
| raw | 102 | 200 | 1,400 | 0 | 0 | 0 | 0 | 19 | 105 s |
| Total | | 1,600 | 11,147 | 53 | 0 | 0 | 0 | 494 | |

- All 53 status-only comparisons are `version-conflict`. The raw worlds never
  fail on either side, so they do not test model-building errors.
- everystate repeated the predictions for the first 100 worlds of each shard only.
- The certificate refuted no world. It did not cover the 1,106 others.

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

## 3. MC_exhaustive

This checks the safety invariants of `MavenResolution.tla` only. It says nothing
about `Resolver.tla`, `Effective.tla` or Maven itself.

| Checker | Result | Generated | Distinct | Queue | Depth | Wall |
|---|---|---|---|---|---|---|
| TLC, 2 workers, 4 GB heap | no error | 33,339,600 | 27,692,448 | 0 | 6 | 384 s |
| everystate, 2 workers, 5 GB limit | out of memory, exit 255 | | | | | 44 s |
| everystate, 1 worker, 6800 MB limit | no error | 33,339,600 | 27,692,448 | 0 | 6 | 232 s |
| everystate, 1 worker, 5 GB limit | no error | 33,339,600 | 27,692,448 | 0 | 6 | 230 s |

The checkers agree when everystate runs with one worker. No run reached the
25 minute timeout. The 5 GB limit was set for this run and is not a default.

### TLC

Commit `b62c31cf0cd73741b1b728f837091eb51a14bd89`, inputs `af0b6724733d801101a735906f12d846fd9f52c5`.

```
$ java -XX:+UseParallelGC -Xmx4g -cp $TLA_JAR tlc2.TLC -workers 2 -metadir DIR -config MC_exhaustive.cfg MC_exhaustive.tla
TLC2 Version 2026.12.24.010009 (rev: 8650790)
Running breadth-first search Model-Checking with fp 110 and seed 8341884387930782361 with 2 workers on 2 cores with 3641MB heap and 64MB offheap memory [pid: 16850] (Linux 6.18.44-fc-v5705 amd64, Ubuntu 21.0.13.1 64bit, MSBDiskFPSet, DiskStateQueue).
Parsing file /home/claude/wp/heavy/MC_exhaustive.tla
Parsing file /home/claude/wp/heavy/MavenResolution.tla
Parsing file /tmp/tlc-13604911219613698569/_TLCTrace.tla (jar:file:/opt/dl/tla2tools.jar!/tla2sany/StandardModules/_TLCTrace.tla)
Parsing file /tmp/tlc-13604911219613698569/Naturals.tla (jar:file:/opt/dl/tla2tools.jar!/tla2sany/StandardModules/Naturals.tla)
Parsing file /tmp/tlc-13604911219613698569/Sequences.tla (jar:file:/opt/dl/tla2tools.jar!/tla2sany/StandardModules/Sequences.tla)
Parsing file /tmp/tlc-13604911219613698569/FiniteSets.tla (jar:file:/opt/dl/tla2tools.jar!/tla2sany/StandardModules/FiniteSets.tla)
Parsing file /tmp/tlc-13604911219613698569/TLC.tla (jar:file:/opt/dl/tla2tools.jar!/tla2sany/StandardModules/TLC.tla)
Parsing file /tmp/tlc-13604911219613698569/TLCExt.tla (jar:file:/opt/dl/tla2tools.jar!/tla2sany/StandardModules/TLCExt.tla)
Parsing file /tmp/tlc-13604911219613698569/Integers.tla (jar:file:/opt/dl/tla2tools.jar!/tla2sany/StandardModules/Integers.tla)
Semantic processing of module Naturals
Semantic processing of module Sequences
Semantic processing of module FiniteSets
Semantic processing of module MavenResolution
Semantic processing of module TLC
Semantic processing of module Integers
Semantic processing of module TLCExt
Semantic processing of module _TLCTrace
Semantic processing of module MC_exhaustive
Linting of module MavenResolution
Linting of module TLCExt
Linting of module _TLCTrace
Linting of module MC_exhaustive
Starting... (2026-12-24 09:25:46)
Computing initial states...
Computed 2 initial states...
Computed 4 initial states...
Computed 8 initial states...
Computed 16 initial states...
Computed 32 initial states...
Computed 64 initial states...
Computed 128 initial states...
Computed 256 initial states...
Computed 512 initial states...
Computed 1024 initial states...
Computed 2048 initial states...
Computed 4096 initial states...
Computed 8192 initial states...
Computed 16384 initial states...
Computed 32768 initial states...
Computed 65536 initial states...
Computed 131072 initial states...
Computed 262144 initial states...
Computed 524288 initial states...
Computed 1048576 initial states...
Computed 2097152 initial states...
Computed 4194304 initial states...
Finished computing initial states: 5647152 distinct states generated at 2026-12-24 09:26:55.
Progress(2) at 2026-12-24 09:26:58: 5,859,771 states generated (5,859,771 s/min), 5,859,770 distinct states found (5,859,770 ds/min), 5,647,150 states left on queue.
Progress(3) at 2026-12-24 09:27:58: 11,939,315 states generated (6,079,544 s/min), 11,939,312 distinct states found (6,079,542 ds/min), 5,647,150 states left on queue.
Progress(4) at 2026-12-24 09:28:58: 17,100,695 states generated (5,161,380 s/min), 17,092,629 distinct states found (5,153,317 ds/min), 5,639,086 states left on queue.
Progress(4) at 2026-12-24 09:29:58: 21,787,371 states generated (4,686,676 s/min), 21,588,583 distinct states found (4,495,954 ds/min), 5,448,361 states left on queue.
Progress(5) at 2026-12-24 09:30:58: 26,314,774 states generated (4,527,403 s/min), 25,062,838 distinct states found (3,474,255 ds/min), 4,395,214 states left on queue.
Progress(6) at 2026-12-24 09:31:58: 31,600,424 states generated (5,285,650 s/min), 27,553,008 distinct states found (2,490,170 ds/min), 1,599,735 states left on queue.
Model checking completed. No error has been found.
  Estimates of the probability that TLC did not check all reachable states
  because two distinct states had the same fingerprint:
  calculated (optimistic):  val = 8.5E-6
  based on the actual fingerprints:  val = 5.8E-5
33339600 states generated, 27692448 distinct states found, 0 states left on queue.
The depth of the complete state graph search is 6.
The average outdegree of the complete state graph is 1 (minimum is 0, the maximum 1 and the 95th percentile is 1).
Finished in 06min 23s at (2026-12-24 09:32:09)
WALL 384s EXIT_CODE 0
```

### everystate, 2 workers, 5 GB limit: out of memory

Commit `ecc95a17d2665ec8432adb36d6b5c1cf1c549b54`, inputs `af0b6724733d801101a735906f12d846fd9f52c5`.

```
$ timeout 25m $EVERYSTATE -workers 2 -Xmx5g -config MC_exhaustive.cfg MC_exhaustive.tla
TLC2 Version 2.19 of 08 August 2024 (everystate 0.4.14)
Running breadth-first search Model-Checking with fp 0 and seed 0 with 2 workers on 2 cores with 0MB heap and 0MB offheap memory (everystate 0.4.14, Rust, HashFPSet, MemStateQueue).
Parsing file /home/claude/wp/heavy/MC_exhaustive.tla
Parsing file /home/claude/wp/heavy/MavenResolution.tla
Semantic processing of module MavenResolution
Semantic processing of module MC_exhaustive
Starting... (2026-12-24 08:32:11)
Error: Java ran out of memory.  Running Java with a larger memory allocation
pool (heap) may fix this.  But it won't help if some state has an enormous
number of successor states, or if TLC must compute the value of a huge set.
java.lang.OutOfMemoryError: everystate exceeded -Xmx5g.
Finished in 44s at (2026-12-24 08:32:55)
WALL 44s EXIT_CODE 255
```

### everystate, 1 worker, 6800 MB limit

Commit `ecc95a17d2665ec8432adb36d6b5c1cf1c549b54`, inputs `af0b6724733d801101a735906f12d846fd9f52c5`.

```
$ timeout 25m $EVERYSTATE -workers 1 -Xmx6800m -config MC_exhaustive.cfg MC_exhaustive.tla
TLC2 Version 2.19 of 08 August 2024 (everystate 0.4.14)
Running breadth-first search Model-Checking with fp 0 and seed 0 with 1 worker on 1 cores with 0MB heap and 0MB offheap memory (everystate 0.4.14, Rust, HashFPSet, MemStateQueue).
Parsing file /home/claude/wp/heavy/MC_exhaustive.tla
Parsing file /home/claude/wp/heavy/MavenResolution.tla
Semantic processing of module MavenResolution
Semantic processing of module MC_exhaustive
Starting... (2026-12-24 08:33:05)
Computing initial states...
Finished computing initial states: 5647152 distinct states generated at 2026-12-24 08:34:13.
Progress(4) at 2026-12-24 08:35:13: 18,165,553 states generated, 18,114,481 distinct states found, 5,596,080 states left on queue.
Progress(5) at 2026-12-24 08:36:13: 26,213,169 states generated, 24,987,109 distinct states found, 4,421,092 states left on queue.
Model checking completed. No error has been found.
  Estimates of the probability that TLC did not check all reachable states
  because two distinct states had the same fingerprint:
  calculated (optimistic):  val = 8.5E-6
33339600 states generated, 27692448 distinct states found, 0 states left on queue.
The depth of the complete state graph search is 6.
The average outdegree of the complete state graph is 1 (minimum is 0, the maximum 1 and the 95th percentile is 1).
Finished in 03min 51s at (2026-12-24 08:36:57)
WALL 232s EXIT_CODE 0
```

### everystate, 1 worker, 5 GB limit

Commit `ecc95a17d2665ec8432adb36d6b5c1cf1c549b54`, inputs `af0b6724733d801101a735906f12d846fd9f52c5`.

```
$ timeout 25m $EVERYSTATE -workers 1 -Xmx5g -config MC_exhaustive.cfg MC_exhaustive.tla
TLC2 Version 2.19 of 08 August 2024 (everystate 0.4.14)
Running breadth-first search Model-Checking with fp 0 and seed 0 with 1 worker on 1 cores with 0MB heap and 0MB offheap memory (everystate 0.4.14, Rust, HashFPSet, MemStateQueue).
Parsing file /home/claude/wp/heavy/MC_exhaustive.tla
Parsing file /home/claude/wp/heavy/MavenResolution.tla
Semantic processing of module MavenResolution
Semantic processing of module MC_exhaustive
Starting... (2026-12-24 08:37:03)
Computing initial states...
Finished computing initial states: 5647152 distinct states generated at 2026-12-24 08:38:10.
Progress(4) at 2026-12-24 08:39:10: 18,127,665 states generated, 18,077,389 distinct states found, 5,596,876 states left on queue.
Progress(5) at 2026-12-24 08:40:10: 26,242,865 states generated, 25,007,421 distinct states found, 4,411,708 states left on queue.
Model checking completed. No error has been found.
  Estimates of the probability that TLC did not check all reachable states
  because two distinct states had the same fingerprint:
  calculated (optimistic):  val = 8.5E-6
33339600 states generated, 27692448 distinct states found, 0 states left on queue.
The depth of the complete state graph search is 6.
The average outdegree of the complete state graph is 1 (minimum is 0, the maximum 1 and the 95th percentile is 1).
Finished in 03min 50s at (2026-12-24 08:40:53)
WALL 230s EXIT_CODE 0
```

## New tla2tools.jar pin, 2026-12-24

The v1.8.0 pre-release was rebuilt (Version 2026.12.24.191811, rev a121004), so
the download no longer matched the pin and CI on main failed. New sha256:
704bd66f31a55be2ae09fa9cda863360711b1bbbb8b24a843911d2e467205cd0.

`checks/compare.py` with this build: all 8 configurations exit as expected, and
TLC and everystate agree on exit code, violated property and state counts.
Not run with this build: MC_exhaustive, matrix.sh and the full suite. The
sections above and coverage/*.json were recorded with the earlier build.

The build changed again the same day (2026-12-24 20:11 UTC, rev cc8aa01). The
tested jar is now kept at checks/vendor/tla2tools-2026.12.24.191811.jar, with
the sha256 above, and checks/fetch-tools.sh copies it instead of downloading.

## Full checks on main with the vendored jar, 2026-12-25

Commit `b7bf4ce`, inputs `2708113e1f2b2ce0c03660e00db15d7423b130ee`, from a fresh clone. This closes the gap named in the previous
section. tla2tools.jar is the one from checks/vendor (Version 2026.12.24.191811, sha256 704bd66f…). The other tools are those of
the table at the top, fetched by checks/fetch-tools.sh.

| Step | Exit | Wall time | Result |
|---|---:|---:|---|
| `sh checks/matrix.sh` | 0 | 381 s | 112 Maven comparisons. 40 TLC runs without an error, 2 with the intended violation of HighestVersionWins. 91 mutations detected, 4 refuted, 32 faults reported by the harness |
| MC_exhaustive, 2 workers, `-Xmx4g`, fp 9 | 0 | 369 s | No error. 33,339,600 states generated, 27,692,448 distinct, 0 left on queue, depth 6. Collision estimate 6.9E-6 |
| `shards.py run full`, shards 0 to 7 of 8 | 0 each | 8,215 s | below |
| `shards.py reconcile full` | 0 | | 48 reports, 0 faults in the partition or coverage |

Shard times were 530, 616, 725, 897, 1768, 1195, 1446 and 1038 s. During the later ones, TLC processes of other work ran on the same two
cores, so the times are no measure of the suite.

A case is one world in one session, 3,719 worlds in 31 sessions:

| Run | Requested | Agreed | Timing | Mismatched | Unknown | Excluded | Timed out |
|---|---:|---:|---:|---:|---:|---:|---:|
| corpus, 219 | 6,789 | 5,324 | 11 | 0 | 0 | 1,454 | 0 |
| plain-2-1500 | 46,500 | 38,072 | 0 | 0 | 0 | 8,428 | 0 |
| rich-3-500 | 15,500 | 12,645 | 30 | 0 | 0 | 2,825 | 0 |
| layered-1-500 | 15,500 | 13,050 | 67 | 0 | 0 | 2,383 | 0 |
| raw-1-500 | 15,500 | 12,678 | 0 | 0 | 0 | 2,822 | 0 |
| managed-1-500 | 15,500 | 12,637 | 0 | 0 | 0 | 2,863 | 0 |
| **full** | **115,289** | **94,406** | **108** | **0** | **0** | **20,775** | **0** |

By source, the compared cases are 40,909 with Maven, 51,352 with the harness, 809 on everystate, 1,228 with the certificate and 216
expectations. The timing cases are weaker: Maven gave one of several results that the model allows. They come from 10 worlds.

| Reason for exclusion | Cases |
|---|---:|
| 3.9.16 has no setting for the transitive manager | 11,157 |
| no hand-derived expectation | 3,503 |
| number 120 or higher, not run on everystate | 2,900 |
| outside the domain of Certificate.tla | 2,491 |
| a model error, not run in the harness | 378 |
| a reactor, not run in the harness | 336 |
| the graph is too large for everystate | 10 |

There is no mismatch, so none is unexplained. coverage/full.json is recorded from this run. The reconciliation against the previous
record came first and found no case that is no longer compared. The only change in the outcomes is that the 52 mismatches of
root-scope-with-both-managers and version-relocation-keeps-scope-management now agree. Their expectations were corrected in b53b206,
after Maven had contradicted them; the reason from the source is in [P5](P5.md). This run changed no model, check or expectation.
Exclusions and timing cases are the same as before, case by case.

Not run here: compare.py, versions.py and the fast suite. They passed in CI on b7bf4ce (run 51669278089). coverage/fast.json
still names the earlier jar. checks/test_shards.py was run here with the new record and passed. The full suite, matrix.sh and
MC_exhaustive were not started in CI.
