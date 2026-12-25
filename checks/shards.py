"""Run a suite of worlds in shards, and check that the shards add up.

A world belongs to a shard by its ID alone: the fixture name, or kind, seed
and number of a generated world. Adding a world moves no other one.

Usage: python3 checks/shards.py run SUITE DIR [--shard I/N]
       python3 checks/shards.py reconcile SUITE DIR [--record]

run writes one report per run of the suite into DIR and goes on after a
mismatch. reconcile works out again which worlds and sessions the suite has.
It does not trust the totals in the reports. It fails if a shard is missing or
there twice, if a world is lost, in two shards or in the wrong one, if a case
has no outcome, and if a case is mismatched, unknown or timed out. It also
fails if a case that coverage/SUITE.json has as compared no longer is.
--record writes that file instead of comparing with it.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback

import corpus
import generate
import real
import real_export
import real_report

COVERAGE = corpus.ROOT / "coverage"
# kind, count and seed of each run. The fixtures have neither count nor seed.
SUITES = {
    "fast": ("default", [("corpus", 0, 0), ("plain", 300, 1), ("rich", 150, 1), ("layered", 150, 1), ("raw", 150, 1),
                         ("managed", 150, 1)]),
    "full": ("all", [("corpus", 0, 0), ("plain", 1500, 2), ("rich", 500, 3), ("layered", 500, 1), ("raw", 500, 1),
                     ("managed", 500, 1)]),
    # Projects from Central, see checks/real.py. Not in CI, because their POMs are not in the repository. The hold-out is
    # run once.
    "real": ("default", [("real", 0, 0)]),
    "hold-out": ("default", [("hold-out", 0, 0)]),
}
REAL = {"real": "run", "hold-out": "hold-out"}
# What decides an outcome. This file is not among them: the reports themselves
# show another partition or suite.
SOURCES = ["Resolver.tla", "Versions.tla", "Certificate.tla", "Effective.tla", "checks/Predict.tla", "checks/Lookups.tla",
           "checks/corpus.py",
           "checks/generate.py", "checks/versions.py", "checks/Observe.java", "checks/Harness.java",
           "checks/plugin.xml"]
# And of the real projects. They do not change the environment of the other suites.
REAL_SOURCES = ["checks/real.py", "checks/real_export.py", "real/selection.json", "real/limits.json"]


def shard_of(name, total):
    return int(hashlib.sha256(name.encode()).hexdigest(), 16) % total


def digest(fixture):
    """Identifies the content behind an ID, without the prose."""
    content = {k: v for k, v in fixture.items() if k not in ("name", "why", "file", "origin")}
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()[:16]


def title(kind, count, seed):
    return f"{kind}-{seed}-{count}" if count else kind


def load(kind, count, seed):
    if kind in REAL:
        return real.fixtures(REAL[kind])
    return generate.named(count, seed, kind) if count else corpus.load()


def names(modes, kind):
    return (real.SESSIONS if kind in REAL else []) + corpus.sessions(modes)


def plan(suite):
    """What the suite must cover: worlds with digests and sessions per run."""
    modes, runs = SUITES[suite]
    return {title(*run): {"worlds": {f["name"]: digest(f) for f in load(*run)}, "sessions": names(modes, run[0])}
            for run in runs}


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def environment(suite="fast"):
    """What all shards must have in common. The sources are hashed, not the
    commit, so that a commit of prose changes nothing."""
    fixtures = sorted(str(p.relative_to(corpus.ROOT)) for p in (corpus.ROOT / "corpus").glob("*.json"))
    sources = "".join(file_hash(corpus.ROOT / name) for name in SOURCES + (REAL_SOURCES if suite in REAL else []) + fixtures)
    java = subprocess.run(["java", "-version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=True).stdout
    return {"sources": hashlib.sha256(sources.encode()).hexdigest(), "tla2tools": file_hash(corpus.TLA),
            "everystate": file_hash(corpus.EVERYSTATE), "java": next(line for line in java.splitlines() if " version " in line),
            **{f"maven {version}": sorted(j.name for j in (home / "lib").glob("maven-resolver-impl-*.jar"))
               for version, (home, _, _) in corpus.VERSIONS.items()}}


def run(suite, folder, index, total):
    folder.mkdir(parents=True, exist_ok=True)
    modes, runs = SUITES[suite]
    known, bad = environment(suite), False
    for item in runs:
        name = title(*item)
        fixtures = [f for f in load(*item) if shard_of(f["name"], total) == index]
        print(f"== {name}, shard {index}/{total}, {len(fixtures)} worlds", flush=True)
        target = folder / f"{suite}-{name}-{index}-of-{total}.json"
        target.unlink(missing_ok=True)
        try:
            if item[0] in REAL:
                store = real_export.Store(os.environ["REAL_CACHE"])
                results, standalone = real.check_all(fixtures, modes, store, folder / f"{item[0]}-worlds", known), {}
            else:
                with tempfile.TemporaryDirectory() as work:
                    results, standalone = corpus.check(fixtures, modes, Path(work), bool(item[1]))
            bad |= corpus.report(fixtures, modes, results, standalone, names(modes, item[0]))
        except Exception:
            # Without a report the reconciliation fails. The other runs go on.
            traceback.print_exc()
            bad = True
            continue
        cases = {session: results.cases.get(session, {}) for session in names(modes, item[0])}
        target.write_text(json.dumps({"suite": suite, "run": name, "shard": index, "of": total, "environment": known,
                                      "worlds": {f["name"]: digest(f) for f in fixtures}, "cases": cases}))
    return bad


def some(names):
    names = sorted(names)
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


def reconcile(suite, wanted, reports):
    """Compare reports with the plan. Returns the faults of the partition and
    the cases of each run."""
    faults, merged = [], {name: {session: {} for session in part["sessions"]} for name, part in wanted.items()}
    totals = sorted({r["of"] for r in reports})
    if len(totals) != 1:
        return [f"the reports are for {totals or 'no'} shards"], merged
    if len({json.dumps(r["environment"], sort_keys=True) for r in reports}) != 1:
        faults.append("the shards had different sources or tools")
    total = totals[0]
    faults += [f"a report of {r['suite']} {r['run']}, which is not in the suite" for r in reports
               if r["suite"] != suite or r["run"] not in wanted]
    for name, part in wanted.items():
        parts = [r for r in reports if r["suite"] == suite and r["run"] == name]
        present = Counter(r["shard"] for r in parts)
        faults += [f"{name}: shard {n}/{total} is missing" for n in range(total) if not present[n]]
        faults += [f"{name}: {count} reports of shard {n}/{total}" for n, count in sorted(present.items()) if count > 1]
        faults += [f"{name}: there is no shard {n}/{total}" for n in sorted(present) if not 0 <= n < total]
        owners = Counter(world for r in parts for world in r["worlds"])
        for label, found in (
                ("lost", part["worlds"].keys() - owners.keys()),
                ("in more than one shard", {w for w, count in owners.items() if count > 1}),
                ("not in the suite", owners.keys() - part["worlds"].keys()),
                ("in the wrong shard", {w for r in parts for w in r["worlds"] if shard_of(w, total) != r["shard"]}),
                ("with another content", {w for r in parts for w, d in r["worlds"].items() if part["worlds"].get(w, d) != d})):
            if found:
                faults.append(f"{name}: {len(found)} worlds {label}: {some(found)}")
        for r in parts:
            faults += [f"{name}: shard {r['shard']} has the unknown session {s}" for s in r["cases"].keys() - set(part["sessions"])]
        for session, cases in merged[name].items():
            for r in parts:
                rows = r["cases"].get(session, {})
                if rows.keys() != r["worlds"].keys():
                    faults.append(f"{name}: shard {r['shard']} {session}: no outcome or no world for"
                                  f" {some(rows.keys() ^ r['worlds'].keys())}")
                strange = {w for w, row in rows.items() if row[0] not in corpus.OUTCOMES}
                if strange:
                    faults.append(f"{name}: shard {r['shard']} {session}: no known outcome for {some(strange)}")
                cases.update(rows)
            count = Counter(row[0] for row in cases.values())
            if sum(count[o] for o in corpus.OUTCOMES) != len(part["worlds"]):
                faults.append(f"{name}: {session}: {sum(count[o] for o in corpus.OUTCOMES)} outcomes for {len(part['worlds'])} worlds")
    return faults, merged


def coverage(wanted, merged, known):
    """The part worth keeping: totals, and which cases were not compared."""
    runs = {}
    for name, part in wanted.items():
        rows = {}
        for session, cases in merged[name].items():
            for world, (outcome, *notes) in cases.items():
                if outcome != "agreed":
                    reason = notes[0] if outcome == "excluded" else ""
                    rows.setdefault((outcome, reason, session), []).append(world)
        # Sessions with the same worlds share an entry.
        groups = {}
        for (outcome, reason, session), worlds in rows.items():
            groups.setdefault((outcome, reason, tuple(sorted(worlds))), []).append(session)
        everything = json.dumps(sorted(part["worlds"].items()))
        # The title of a generated run implies its IDs.
        listed = {} if name != "corpus" and name not in REAL else {"names": sorted(part["worlds"])}
        runs[name] = {"worlds": len(part["worlds"]), **listed, "digest": hashlib.sha256(everything.encode()).hexdigest(),
                      "sessions": {s: dict(Counter(row[0] for row in cases.values())) for s, cases in merged[name].items()},
                      "other": [{"outcome": o, **({"reason": reason} if reason else {}), "sessions": sessions,
                                 "worlds": "all" if len(worlds) == len(part["worlds"]) else list(worlds)}
                                for (o, reason, worlds), sessions in groups.items()]}
    return {"environment": known, "runs": runs}


def shrunk(old, wanted, merged):
    """Worlds and cases that the stored coverage has and this run has not."""
    faults = []
    for name, stored in old["runs"].items():
        if name not in wanted:
            faults.append(f"{name}: the stored coverage has this run, the suite has not")
            continue
        worlds = wanted[name]["worlds"].keys()
        names = set(stored.get("names", worlds))
        if names - worlds:
            faults.append(f"{name}: worlds of the stored coverage are gone: {some(names - worlds)}")
        for session in stored["sessions"]:
            before = {w for row in stored["other"] if session in row["sessions"] and row["outcome"] not in corpus.COMPARED
                      for w in (names if row["worlds"] == "all" else row["worlds"])}
            now = {w for w, row in merged[name].get(session, {}).items() if row[0] in corpus.COMPARED}
            if (names & worlds) - before - now:
                faults.append(f"{name}: {session} no longer compares {some((names & worlds) - before - now)}")
    return faults


def judge(suite, folder, record):
    wanted = plan(suite)
    reports = [json.loads(p.read_text()) for p in sorted(folder.rglob(f"{suite}-*.json"))
               # check_all keeps its worlds in a folder beside the reports.
               if not p.parent.name.endswith("-worlds")]
    faults, merged = reconcile(suite, wanted, reports)
    everything = Counter()
    for name, sessions in merged.items():
        for source in dict.fromkeys(s.split()[0] for s in sessions):
            count = Counter(row[0] for s, rows in sessions.items() if s.split()[0] == source for row in rows.values())
            everything += count
            print(f"{name} {source}: {corpus.summary(count)}")
    bad = {}
    for sessions in merged.values():
        for session, rows in sessions.items():
            for world, row in rows.items():
                if row[0] in ("mismatched", "unknown", "timed-out"):
                    bad.setdefault((row[0], world), []).append(session)
    for (outcome, world), sessions in sorted(bad.items()):
        print(f"{outcome.upper()} {world} in {len(sessions)} sessions: {', '.join(sessions)}")
    extra = {}
    if suite in REAL and not faults:
        extra["funnel"] = real_report.funnel(REAL[suite], folder / f"{suite}-worlds")
        real_report.show(extra["funnel"])
    stored = COVERAGE / f"{suite}.json"
    if record and not faults:
        stored.parent.mkdir(exist_ok=True)
        stored.write_text(json.dumps({**coverage(wanted, merged, reports[0]["environment"]), **extra}, indent=1) + "\n")
    elif stored.exists() and not faults:
        old = json.loads(stored.read_text())
        faults += shrunk(old, wanted, merged)
        for key in sorted(k for k, v in reports[0]["environment"].items() if old["environment"].get(k) != v):
            print(f"{stored.name} was recorded with another value of {key}: {old['environment'].get(key)}")
    for fault in faults:
        print("FAULT", fault)
    print(f"{len(reports)} reports, {len(faults)} faults in the partition or coverage")
    print(f"{suite}: {corpus.summary(everything)}")
    return bool(faults or bad)


def main():
    options = argparse.ArgumentParser()
    options.add_argument("action", choices=("run", "reconcile"))
    options.add_argument("suite", choices=SUITES)
    options.add_argument("folder", type=Path)
    options.add_argument("--shard", default="0/1", help="index and number of shards, from 0/N to N-1/N")
    options.add_argument("--record", action="store_true")
    args = options.parse_args()
    if args.action == "reconcile":
        sys.exit(judge(args.suite, args.folder, args.record))
    index, total = map(int, args.shard.split("/"))
    if not 0 <= index < total:
        options.error(f"There is no shard {args.shard}")
    sys.exit(run(args.suite, args.folder, index, total))


if __name__ == "__main__":
    main()
