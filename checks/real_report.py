"""The funnel of the real projects, for coverage/real.json and the console.

The headline counts the sessions of Maven alone: one case is one project in
one session with a collector that is the default of its version. The other
sessions check the closure, the translation and the model, and are listed in
the runs. LINE is the number of compared projects under the literal profile
rule below which the plan calls the comparison too thin.
"""
from collections import Counter
import json

import corpus
import real

STEPS = ("sampled", "translated", "closed", "model completed", "compared")
LINE = 30


def project(row, lock, kept):
    """One line of the report. kept is what real.check_all wrote."""
    cases, facts = kept["cases"], kept["facts"]
    entry = {"rank": row["rank"], "project": row["project"], "steps": ["sampled"]}
    if "excluded" in lock or "excluded" in facts:
        reason, detail = facts.get("excluded") or (lock["excluded"], lock["detail"])
        return {**entry, "excluded": reason, "detail": detail}
    entry["steps"].append("translated")
    if "gave-up" in lock:
        return {**entry, "timed out": lock["gave-up"]}
    entry["steps"].append("closed")
    # Profiles that the literal rule excludes, although no field that is read uses their properties.
    entry["stratum"] = "unread-only" if lock["unread"] else "literal"
    entry["unread profiles"], entry["absent"] = lock["unread"], lock["absent"]
    entry["features"] = {k: v for k, v in facts["features"].items() if v}
    stubs = sorted({name for names in facts.get("stand-ins", {}).values() for name in names})
    if stubs:
        entry["stand-ins"] = stubs
    late = {session: notes for session, (outcome, *notes) in cases.items() if outcome == "timed-out"}
    if late:
        entry["timed out"] = late
    if facts["graph"]:
        entry["steps"].append("model completed")
        entry["graph"] = facts["graph"]
    outcomes = {s: r[0] for s, r in cases.items() if s.startswith("maven ")}
    entry["maven"] = outcomes
    if any(o in corpus.COMPARED for o in outcomes.values()):
        entry["steps"].append("compared")
        # Agreement on a failure or on nothing says less than agreement on a classpath.
        entry["result"] = ("error" if set(facts["status"].values()) != {"ok"} else "classpath" if max(facts["graph"].values()) else "empty")
    bad = {s: notes for s, (outcome, *notes) in cases.items() if outcome in ("mismatched", "unknown")}
    if bad:
        entry["differences"] = bad
    return entry


def headline(rows):
    """Projects and Maven cases of a set of compared projects."""
    sizes = sorted(max(r["graph"].values()) for r in rows)
    count = lambda some: dict(Counter(o for r in some for o in r["maven"].values() if o != "excluded"))
    results = {kind: [r for r in rows if r["result"] == kind] for kind in ("classpath", "empty", "error")}
    return {"projects": len(rows), "maven cases": count(rows),
            "by result": {kind: {"projects": len(some), "maven cases": count(some)} for kind, some in results.items()},
            "graph size": {"median": sizes[len(sizes) // 2], "largest": sizes[-1]} if sizes else {}}


def funnel(which, folder):
    known = real.locks()
    rows = [project(r, known[r["project"]], json.loads((folder / (r["project"].replace(":", "_") + ".json")).read_text()))
            for r in real.ranked(which)]
    compared = [r for r in rows if "compared" in r["steps"]]
    literal = [r for r in compared if r["stratum"] == "literal"]
    return {"steps": {step: sum(step in r["steps"] for r in rows) for step in STEPS},
            "maven sessions": sorted({s for r in compared for s, o in r["maven"].items() if o != "excluded"}),
            "compared": headline(compared), "literal": headline(literal),
            "unread-only": headline([r for r in compared if r["stratum"] != "literal"]),
            "stop line": f"{len(literal)} compared under the literal rule, the plan wants {LINE}",
            "excluded": dict(Counter(r["excluded"] for r in rows if "excluded" in r)),
            "timed out, not compared": [r["project"] for r in rows if "timed out" in r],
            "worlds with a difference": [r["project"] for r in rows if "differences" in r],
            "compared worlds with": dict(Counter(k for r in compared for k in r["features"]).most_common()),
            "projects": rows}


def show(found):
    for key, value in found.items():
        if key != "projects":
            print(f"{key}: {value}")
    for r in found["projects"]:
        if "excluded" in r:
            print(f"EXCLUDED {r['rank']} {r['project']}: {r['excluded']}, {r['detail']}")
        elif "timed out" in r:
            print(f"TIMED OUT {r['rank']} {r['project']}: {r['timed out']}")
