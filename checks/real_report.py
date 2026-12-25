"""The funnel of the real projects, for coverage/real.json and the console."""
from collections import Counter
import json

import corpus
import real

STEPS = ("sampled", "translated", "closed", "model completed", "compared")


def project(row, lock, kept):
    """One line of the report. kept is what real.check_all wrote."""
    cases, facts = kept["cases"], kept["facts"]
    entry = {"rank": row["rank"], "project": row["project"], "steps": ["sampled"]}
    if "excluded" in lock:
        return {**entry, "excluded": lock["excluded"], "detail": lock["detail"]}
    entry["steps"].append("translated")
    if "gave-up" in lock:
        return {**entry, "timed out": lock["gave-up"]}
    entry["steps"].append("closed")
    # Profiles that the plan would exclude, although no field that is read uses their properties.
    entry["unread profiles"] = lock["unread"]
    entry["absent"] = lock["absent"]
    entry["features"] = {k: v for k, v in facts["features"].items() if v}
    late = {session: notes for session, (outcome, *notes) in cases.items() if outcome == "timed-out"}
    if late:
        entry["timed out"] = late
    if facts["graph"]:
        entry["steps"].append("model completed")
        entry["graph"] = facts["graph"]
    if any(s.startswith("maven ") and row[0] in corpus.COMPARED for s, row in cases.items()):
        entry["steps"].append("compared")
        # Agreement on a failure says less than agreement on a classpath.
        entry["maven"] = sorted(set(facts["status"].values()))
    bad = {s: notes for s, (outcome, *notes) in cases.items() if outcome in ("mismatched", "unknown")}
    if bad:
        entry["differences"] = bad
    return entry


def funnel(which, folder):
    known = real.locks()
    rows = [project(r, known[r["project"]], json.loads((folder / (r["project"].replace(":", "_") + ".json")).read_text()))
            for r in real.ranked(which)]
    compared = [r for r in rows if "compared" in r["steps"]]
    ok = [r for r in compared if r["maven"] == ["ok"]]
    sizes = sorted(max(r["graph"].values()) for r in compared)
    middle = lambda share: sizes[min(len(sizes) - 1, int(share * len(sizes)))] if sizes else 0
    strict = [r for r in compared if not r["unread profiles"]]
    return {"steps": {step: sum(step in r["steps"] for r in rows) for step in STEPS},
            "compared under the literal profile rule": len(strict),
            "excluded": dict(Counter(r["excluded"] for r in rows if "excluded" in r)),
            "compared with a classpath": len(ok), "of these with an empty graph": sum(not max(r["graph"].values()) for r in ok),
            "compared with an error in every session or some": len(compared) - len(ok),
            "worlds with a difference": [r["project"] for r in rows if "differences" in r],
            "graph size": {"smallest": middle(0), "median": middle(.5), "nine tenths": middle(.9), "largest": sizes[-1] if sizes else 0},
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
