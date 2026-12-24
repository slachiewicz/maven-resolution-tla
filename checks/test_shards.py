"""Prove that the reconciliation of checks/shards.py detects faults.

It makes reports for the real worlds of the fast suite in which every case
agrees, breaks one thing at a time, and expects the named message and a
failing exit. No model checker and no Maven is needed. The worlds that the
regressions come from must also still be what their seeds generate.
"""
import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile

import corpus
import generate
import shards

TOTAL = 4


def reports(wanted):
    result = []
    for name, part in wanted.items():
        for index in range(TOTAL):
            worlds = {w: d for w, d in part["worlds"].items() if shards.shard_of(w, TOTAL) == index}
            result.append({"suite": "fast", "run": name, "shard": index, "of": TOTAL, "environment": {"sources": "same"},
                           "worlds": worlds, "cases": {s: {w: ["agreed"] for w in worlds} for s in part["sessions"]}})
    return result


def reconcile(parts, record=False):
    """The real command on report files. Returns whether it fails, and its output."""
    with tempfile.TemporaryDirectory() as folder:
        for number, part in enumerate(parts):
            Path(folder, f"fast-{number}.json").write_text(json.dumps(part))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            failed = shards.judge("fast", Path(folder), record)
    return bool(failed), output.getvalue()


def lose(part, world):
    part["worlds"].pop(world)
    for cases in part["cases"].values():
        cases.pop(world)


def share(part, other, world):
    other["worlds"][world] = part["worlds"][world]
    for session, cases in other["cases"].items():
        cases[world] = part["cases"][session][world]


# Each takes the reports, of which the first two are shards 0 and 1 of the
# fixtures, and a world and a session of shard 0.
FAULTS = [
    ("a missing shard", lambda r, w, s: r.pop(1), "corpus: shard 1/4 is missing"),
    ("a run without any shard", lambda r, w, s: r.__delitem__(slice(4)), "corpus: shard 0/4 is missing"),
    ("no report at all", lambda r, w, s: r.clear(), "the reports are for no shards"),
    ("a shard that ran twice", lambda r, w, s: r.append(copy.deepcopy(r[0])), "corpus: 2 reports of shard 0/4"),
    ("an overlapping shard", lambda r, w, s: share(r[0], r[1], w), "worlds in more than one shard"),
    ("a world that moved to another shard", lambda r, w, s: (share(r[0], r[1], w), lose(r[0], w)), "worlds in the wrong shard"),
    ("a lost world", lambda r, w, s: lose(r[0], w), "corpus: 1 worlds lost"),
    ("a world lost from one session", lambda r, w, s: r[0]["cases"][s].pop(w), "no outcome or no world for"),
    ("a lost session", lambda r, w, s: r[0]["cases"].pop(s), "no outcome or no world for"),
    ("an outcome without a world", lambda r, w, s: r[0]["worlds"].pop(w), "no outcome or no world for"),
    ("an outcome that does not exist", lambda r, w, s: r[0]["cases"][s].update({w: ["skipped"]}), "no known outcome"),
    ("an unknown world", lambda r, w, s: r[0]["worlds"].update({"invented": "0"}), "worlds not in the suite"),
    ("a world with another content", lambda r, w, s: r[0]["worlds"].update({w: "0"}), "worlds with another content"),
    ("another number of shards", lambda r, w, s: r[0].update(of=5), "the reports are for [4, 5] shards"),
    ("another shard number", lambda r, w, s: r[0].update(shard=7), "there is no shard 7/4"),
    ("other sources", lambda r, w, s: r[0].update(environment={"sources": "other"}), "different sources or tools"),
    ("a mismatched case", lambda r, w, s: r[0]["cases"][s].update({w: ["mismatched", "x"]}), "MISMATCHED "),
    ("an unknown case", lambda r, w, s: r[0]["cases"][s].update({w: ["unknown", "x"]}), "UNKNOWN "),
    ("a case that timed out", lambda r, w, s: r[0]["cases"][s].update({w: ["timed-out"]}), "TIMED-OUT "),
]


def check_partition(wanted):
    for total in (1, 3, TOTAL):
        for part in wanted.values():
            owners = [shards.shard_of(w, total) for w in part["worlds"]]
            if not set(owners) <= set(range(total)):
                raise RuntimeError(f"A world outside {total} shards")
    good = reports(wanted)
    # Neither the order of the files nor an exclusion is a fault.
    session = "maven 3.9.16 bf/true"
    world = next(iter(good[0]["worlds"]))
    for label, change in (("control", lambda r: None), ("another order", lambda r: r.reverse()),
                          ("an excluded case", lambda r: r[0]["cases"][session].update({world: ["excluded", "x"]}))):
        parts = copy.deepcopy(good)
        change(parts)
        failed, output = reconcile(parts)
        if failed:
            raise RuntimeError(f"Reconciliation and {label}: {output}")
    for label, change, message in FAULTS:
        parts = copy.deepcopy(good)
        change(parts, world, session)
        failed, output = reconcile(parts)
        if not failed or message not in output:
            raise RuntimeError(f"Reconciliation and {label}: failed {failed}, {output[-2000:]}")
        print(f"Reconciliation reports {label}")
    check_coverage(good, world, session)


def check_coverage(good, world, session):
    """What was compared once must stay compared."""
    failed, _ = reconcile(good, record=True)
    if failed or reconcile(good)[0]:
        raise RuntimeError("Coverage and the same reports")
    parts = copy.deepcopy(good)
    parts[0]["cases"][session][world] = ["excluded", "x"]
    failed, output = reconcile(parts)
    if not failed or f"{session} no longer compares {world}" not in output:
        raise RuntimeError(f"Coverage and an excluded case: {output}")
    print("Reconciliation reports a case that is no longer compared")
    stored = shards.COVERAGE / "fast.json"
    old = json.loads(stored.read_text())
    old["runs"]["corpus"]["names"].append("removed-fixture")
    stored.write_text(json.dumps(old))
    failed, output = reconcile(good)
    if not failed or "are gone: removed-fixture" not in output:
        raise RuntimeError(f"Coverage and a removed fixture: {output}")
    print("Reconciliation reports a removed fixture")
    # A faulty run must not become the stored coverage.
    before = stored.read_text()
    if not reconcile(good[1:], record=True)[0] or stored.read_text() != before:
        raise RuntimeError("Coverage was recorded from a faulty partition")
    print("Reconciliation records no faulty partition")


def check_outcomes():
    results = corpus.Outcomes(["a", "b", "c", "d", "e"])
    ok = {"status": "ok"}
    results.judge("s", 0, ok, [])
    results.judge("s", 1, ok, ["difference"])
    results.judge("s", 2, ok, [], "one of several results")
    results.judge("s", 3, {"status": "timeout"}, [])
    results.judge("s", 4, {"status": "not observed"}, ["difference"])
    if [row[0] for row in results.cases["s"].values()] != ["agreed", "mismatched", "timing", "timed-out", "unknown"]:
        raise RuntimeError(results.cases)
    try:
        results.add("s", 0, "agreed")
    except RuntimeError:
        print("A second outcome for a case is refused")
    else:
        raise RuntimeError("A second outcome for a case was accepted")
    for status, expected in (("incomplete", True), ("unknown failure", True), ("unknown/some text", True),
                             ("missing/g:x:jar:1 unknown/some text", True), ("model-error/invalid,unknown (text)", True),
                             ("model-error/none of its own, but w7:app:1", True), ("ok", False), ("endless", False),
                             ("missing/g:unknown:jar:1", False), ("model-error/foreign (text)", False)):
        if corpus.cannot_tell({"status": status}) != expected:
            raise RuntimeError(f"Outcome of the status {status}")
    print("Unreadable results count as unknown")


def check_origins():
    """The unreduced world behind a regression is found by its ID."""
    for fixture in corpus.load():
        if "origin" in fixture:
            kind, seed, number = fixture["origin"]["world"].split("-")
            whole = generate.named(int(number) + 1, int(seed), kind)[-1]
            if shards.digest(whole) != fixture["origin"]["digest"]:
                raise RuntimeError(f"{fixture['name']}: {whole['name']} is not the world that it was")
            print(f"{fixture['name']} still has its origin {whole['name']}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as scratch:
        # Not the stored coverage of the repository.
        shards.COVERAGE = Path(scratch)
        check_partition(shards.plan("fast"))
    check_outcomes()
    check_origins()
