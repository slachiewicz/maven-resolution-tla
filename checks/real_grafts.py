"""Graft the hand-made fixtures onto real projects, and ask Maven.

Usage: python3 checks/real_grafts.py choose CACHE
       python3 checks/real_grafts.py check CACHE OUT [PART/PARTS]
       python3 checks/real_grafts.py unedited CACHE
       python3 checks/real_grafts.py report OUT...

A real project that agrees with Maven says little if it would agree with a
wrong model too. The wrong models here are the faults of checks/mutations.py,
each with a fixture that detects it. A graft puts the dependencies, rules and
relocations of a fixture into a locked project. Its artifacts become further
versions of POMs that the project has. They keep their own dependencies,
parents and properties, so the rule has to hold among those.

choose keeps grafts to which a fault gives another result than the model
does. Maven takes no part in that. The choice is in real/grafts.json. check
compares each one with Maven and the harness as checks/real.py does. unedited
finds what the projects notice as they are, for comparison.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import copy
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import time

import corpus
import mutations
import real
import real_export as export
import versions

CHOICE, UNEDITED, RESULT = real.FOLDER / "grafts.json", real.FOLDER / "unedited.json", corpus.ROOT / "coverage/real-grafts.json"
# Projects per fault, and per fixture that belongs to no fault.
FAULT, OTHER = 4, 1
# Characters of a world. Evaluating a larger one for every graft takes too long.
LARGE = 60_000
RESULTS = ("status", "artifacts", *corpus.KINDS)
MODULES = (("Resolver.tla", mutations.RESOLVER_FAULTS), ("Effective.tla", mutations.EFFECTIVE_FAULTS),
           ("checks/Predict.tla", mutations.PREDICT_FAULTS))


def faults():
    """Every fault that the fixtures detect: the changed modules and the fixture."""
    return {f"{module.removeprefix('checks/')}: {label}": (mutations.mutate(module, before, after, label), fixture)
            for module, rows in MODULES for label, before, after, fixture in rows}


# -- the model alone ------------------------------------------------------------

@contextmanager
def default_sessions():
    """Only the sessions of Maven that check compares. The others cost time."""
    before = corpus.SESSIONS, corpus.ALONE
    wanted = {(v, m) for v in corpus.VERSIONS for m in corpus.chosen(v, "default") if corpus.maven_can(v, m)}
    corpus.SESSIONS, corpus.ALONE = {k: s for k, s in before[0].items() if k[:2] in wanted}, {}
    try:
        yield
    finally:
        corpus.SESSIONS, corpus.ALONE = before


def results(worlds, work, changed=None):
    """What Maven shows of each world, per session. None if the evaluation
    ends with an error, which a fault can cause."""
    if not worlds:
        return []
    try:
        found = corpus.predict_part(worlds, "tlc", work, changed, limits=["-Xmx2g"], timeout=600)
    except (RuntimeError, subprocess.TimeoutExpired):
        if len(worlds) == 1:
            return [None]
        half = len(worlds) // 2
        return results(worlds[:half], work, changed) + results(worlds[half:], work, changed)
    return [{" ".join(k): {f: p[f] for f in RESULTS} for k, p in ((k, corpus.normalize(p)) for k, p in row.items() if k != "certificate")}
            for row in found]


def certain(result):
    """The result of no session depends on timing."""
    return result is not None and all(result[key] == result[key.rpartition(" ")[0] + " late"] for key in result)


def reach(planted, work):
    """Why no graft can show a fault, by fault. The fixture that detects it
    has a reactor or a command line, or shows nothing in these sessions."""
    fixtures, reasons = {f["name"]: corpus.world(f) for f in corpus.load()}, {}
    for label, (_, name) in planted.items():
        if not graftable(fixtures[name]):
            reasons[label] = "needs a reactor" if fixtures[name]["modules"] else "needs a command line"
    asked = [label for label in planted if label not in reasons]
    good = results([fixtures[planted[label][1]] for label in asked], work)
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        for label, one, other in zip(asked, good, pool.map(lambda x: results([fixtures[planted[x][1]]], work, planted[x][0])[0], asked)):
            if other == one:
                reasons[label] = "shows only with another collector setting or manager"
    return reasons


def graftable(world):
    return not (world["modules"] or world["user"] or world["on"] or world["off"])


# -- grafts -----------------------------------------------------------------------

def pieces(pom):
    return [pom, *pom["profiles"]]


def renamed(text):
    """A version of the fixture as one that no real project has. The order
    stays, also in ranges: 1 becomes 9001."""
    return re.sub(r"(?<![\w.{-])(\d)", r"900\1", text)


def names(fixture):
    """The artifacts of a fixture, without the project."""
    poms = [fixture["app"], *fixture["poms"].values()]
    rows = [d for p in poms for x in pieces(p) for d in x["deps"] + x["managed"]] + [t for p in poms for t in p["moved"] + p["parent"]]
    return sorted({f"{d['g']}:{d['a']}" for d in rows} | {k.rpartition(":")[0] for k in fixture["poms"]})


def scions(world, result):
    """The POMs of a project that can stand for artifacts of a fixture. Those
    of the graph come first. The project must not declare them itself, and a
    further version must not need further versions of its siblings."""
    app = [world["app"]]
    while app[-1]["parent"] and (above := ":".join(app[-1]["parent"][0][k] for k in ("g", "a", "ver"))) in world["poms"]:
        app.append(world["poms"][above])
    taken = {f"{d['g']}:{d['a']}" for p in app for x in pieces(p) for d in x["deps"] + x["managed"]} | {f"{p['g']}:{p['a']}" for p in app}
    graph = {f"{a[0]}:{a[1]}:{a[2]}" for a in result["3.10.3 bf/versioned late"]["artifacts"]}
    found = {}
    for key in sorted(world["poms"], key=lambda k: (k not in graph, k)):
        rows = [d for x in pieces(world["poms"][key]) for d in x["deps"] + x["managed"]]
        if key.rpartition(":")[0] not in taken and not any("version}" in d["ver"] for d in rows) and not world["poms"][key]["moved"]:
            found.setdefault(key.rpartition(":")[0], key)
    return list(found.values())


def graft(world, fixture, stock):
    """Put a fixture into a project. stock maps the artifacts of the fixture
    to the POMs that stand for them. One without gets a POM of its own."""
    world, fixture = copy.deepcopy(world), copy.deepcopy(fixture)

    def place(d):
        """Rename the coordinates of a dependency, parent, relocation or exclusion."""
        own = stock.get(f"{d['g']}:{d['a']}")
        group, name = own.split(":")[:2] if own else ("graft" if d["g"] == corpus.GROUP else f"graft.{d['g']}" if d["g"] not in ("", "*") else d["g"], d["a"])
        # A pattern like g:* means the group of the fixture, which has no counterpart.
        return {**d, "g": group, "a": name, **({"ver": renamed(d["ver"])} if "ver" in d else {}),
                **({"excl": [place(x) for x in d["excl"]]} if "excl" in d else {})}

    def content(target, source, first):
        """Add the declarations of a fixture's POM to a real one."""
        for key in ("deps", "managed"):
            own = [place(d) for d in source[key]]
            target[key] = own + target[key] if first else target[key] + own
        target["props"] = {**target["props"], **{k: renamed(v) for k, v in source["props"].items()}}

    def join(target, source, first=True):
        content(target, source, first)
        for profile in source.get("profiles", []):
            new = {**profile, "deps": [], "managed": [], "props": {}}
            content(new, profile, True)
            target["profiles"] = [*target["profiles"], new]

    app, above = fixture["app"], None
    if app["parent"]:
        # The parent of the fixture's project becomes part of the real parent.
        above = ":".join(app["parent"][0][k] for k in ("g", "a", "ver"))
        if not world["app"]["parent"]:
            raise ValueError("the project has no parent")
        real_one = ":".join(world["app"]["parent"][0][k] for k in ("g", "a", "ver"))
        if above in fixture["poms"]:
            join(world["poms"][real_one], fixture["poms"].pop(above))
        else:
            del world["poms"][real_one]
    join(world["app"], app)
    for key, pom in fixture["poms"].items():
        own = stock.get(key.rpartition(":")[0])
        at = place({"g": pom["g"] or key.split(":")[0], "a": pom["a"], "ver": key.split(":")[2]})
        new = copy.deepcopy(world["poms"][own]) if own else {"parent": [], "props": {}, "deps": [], "managed": [], "moved": [], "profiles": []}
        new |= at
        join(new, pom)
        for part in ("moved", "parent"):
            new[part] = [place(t) for t in pom[part]] or new[part]
        world["poms"][":".join(at[k] for k in ("g", "a", "ver"))] = new
    # A parent that became part of a real one has no versions of its own.
    for ga, known in [(g, k) for g, k in fixture["available"].items() if any(key.rpartition(":")[0] == g for key in fixture["poms"])]:
        at = place(dict(zip(("g", "a"), ga.split(":"))))
        world["available"][f"{at['g']}:{at['a']}"] = [renamed(v) for v in known]
    world["files"] = [*world["files"], *fixture["files"]]
    return complete(world)


def complete(world):
    """The order of the versions and the ranges that are new."""
    parts = [x for p in [world["app"], *world["poms"].values()] for x in pieces(p)]
    texts = {d["ver"] for x in parts for d in x["deps"] + x["managed"]} | {v for x in parts for v in x["props"].values()}
    texts |= {k.split(":")[2] for k in world["poms"]} | {v for known in world["available"].values() for v in known}
    texts = {t for t in texts if t and "${" not in t}
    world["ranges"] = {t: versions.constraint(t) for t in texts if t[:1] in ("[", "(")}
    # As in corpus.world, only a range needs metadata, and as in real_export.world, only then the order must be known.
    for t in (texts | {r["text"] for c in world["ranges"].values() for r in c if r["text"]}) - set(world["ranges"]) - set(world["items"]):
        try:
            world["items"][t] = versions.items(t)
        except ValueError:
            if world["ranges"]:
                raise
    return world


def propose(project, world, result, name, fixture):
    """The graft of a fixture onto a project, always the same one."""
    known, wanted = scions(world, result), names(fixture)
    parent = {f"{t['g']}:{t['a']}" for t in fixture["app"]["parent"]}
    random.Random(f"{project} {name}").shuffle(wanted)
    stock = dict(zip([n for n in wanted if n not in parent], known))
    if not stock and not parent:
        return None
    try:
        return {"project": project, "fixture": name, "stock": dict(sorted(stock.items()))}, graft(world, fixture, stock)
    except ValueError:
        return None


# -- the choice -------------------------------------------------------------------

def locked(store):
    """The projects that have a translation, in the order of their rank."""
    known = real.locks()
    return {r["project"]: export.rebuild(known[r["project"]], store) for which in ("run", "hold-out") for r in real.ranked(which)
            if "files" in known.get(r["project"], {})}


def noticing(pairs, planted, work):
    """For each fault the positions of those pairs (world, result) that
    notice it. An evaluation that ends with an error notices nothing."""
    def one(label):
        found = results([w for w, _ in pairs], work, planted[label][0])
        return label, [i for i, (other, (_, good)) in enumerate(zip(found, pairs)) if other is not None and other != good]
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        return dict(pool.map(one, planted))


def choose(store):
    planted, start = faults(), time.time()
    fixtures = {f["name"]: w for f in corpus.load() if graftable(w := corpus.world(f))}
    with tempfile.TemporaryDirectory() as work, default_sessions():
        reasons = reach(planted, work)
        plain = {n: w for n, w in locked(store).items() if w["app"]["deps"] and len(json.dumps(w)) < LARGE}
        plain_results = dict(zip(plain, results(list(plain.values()), work)))
        plain = {n: w for n, w in plain.items() if certain(plain_results[n]) and plain_results[n]["3.10.3 bf/versioned late"]["artifacts"]}
        print(f"{len(plain)} projects, {len(planted)} faults, {len(reasons)} out of reach, {time.time() - start:.0f} s", flush=True)
        chosen, sparse = {}, {}

        def offers(name):
            """All grafts of a fixture with their results, those with the most real POMs first."""
            order = sorted(plain, key=lambda p: random.Random(f"{name} {p}").random())
            made = [g for p in order if (g := propose(p, plain[p], plain_results[p], name, fixtures[name]))]
            made.sort(key=lambda g: -len(g[0]["stock"]))
            return [(g, w, r) for (g, w), r in zip(made, results([w for _, w in made], work)) if certain(r)]

        def keep(entry):
            chosen[entry[0]["project"], entry[0]["fixture"]] = entry

        for label, (changed, name) in planted.items():
            if label in reasons:
                continue
            made = offers(name)
            seen = noticing([(w, r) for _, w, r in made], {label: planted[label]}, work)[label]
            # Those that are chosen already come first, then projects that have few grafts.
            uses = Counter(p for p, _ in chosen)
            seen.sort(key=lambda i: ((made[i][0]["project"], name) not in chosen, uses[made[i][0]["project"]], i))
            for i in seen[:FAULT]:
                keep(made[i])
            sparse[label] = len(seen)
            print(f"{label}: noticed by {len(seen)} of {len(made)} grafts of {name}, {time.time() - start:.0f} s", flush=True)
        for name in sorted(fixtures.keys() - {f for _, f in chosen}):
            uses = Counter(p for p, _ in chosen)
            made = offers(name)
            for entry in sorted(made[:12], key=lambda e: uses[e[0]["project"]])[:OTHER]:
                keep(entry)
        print(f"{len(chosen)} grafts, {time.time() - start:.0f} s", flush=True)
        rows = list(chosen.values())
        noticed = noticing([(w, r) for _, w, r in rows], {k: v for k, v in planted.items() if k not in reasons}, work)
    grafts = [{**g, "notices": sorted(label for label in noticed if i in noticed[label])} for i, (g, _, _) in enumerate(rows)]
    CHOICE.write_text(json.dumps({"projects": list(plain), "fixtures": len(fixtures), "out of reach": reasons,
                                  "grafts noticing": sparse,
                                  # On every project the result depends on timing, or the evaluation fails.
                                  "without a graft": sorted(fixtures.keys() - {f for _, f in chosen}), "grafts": grafts}, indent=1) + "\n")


def unedited(store):
    """Which faults the projects notice as they are, large ones included."""
    planted, plain, start, noticed = faults(), locked(store), time.time(), {}
    with tempfile.TemporaryDirectory() as work, default_sessions():
        # Without a dependency or a parent there is nothing to get wrong.
        some = [n for n, w in plain.items() if w["app"]["deps"] or w["app"]["parent"]]
        small = [n for n in some if len(json.dumps(plain[n])) < LARGE]
        for group in [small, *([n] for n in some if n not in small)]:
            pairs = list(zip([plain[n] for n in group], results([plain[n] for n in group], work)))
            for label, rows in noticing(pairs, planted, work).items():
                noticed.setdefault(label, []).extend(group[i] for i in rows)
            print(f"{len(group)} projects, {sum(map(bool, noticed.values()))} faults noticed so far, {time.time() - start:.0f} s", flush=True)
    UNEDITED.write_text(json.dumps({"projects": len(plain), "noticed": noticed}, indent=1) + "\n")


# -- Maven ------------------------------------------------------------------------

def check(store, out, part):
    """Compare the chosen grafts with Maven and the harness. What is in out
    already is not run again."""
    index, total = map(int, part.split("/"))
    plain, bad, done = locked(store), False, json.loads(out.read_text()) if out.exists() else {}
    fixtures = {f["name"]: f for f in corpus.load()}
    for number, row in enumerate(json.loads(CHOICE.read_text())["grafts"]):
        name = f"{row['fixture']} on {row['project']}"
        if number % total != index or name in done:
            continue
        start = time.time()
        item = {**graft(plain[row["project"]], corpus.world(fixtures[row["fixture"]]), row["stock"]), "real": row["project"]}
        with tempfile.TemporaryDirectory() as work:
            found, _ = corpus.check([{"name": name, "world": item}], "default", Path(work), limits={"tlc": real.engine("tlc")})
        done[name] = {"stock": row["stock"], **{k: found.facts[k] for k in ("status", "graph")},
                      "cases": {session: rows[name] for session, rows in found.cases.items()}}
        out.write_text(json.dumps(done, indent=1) + "\n")
        for line in found.lines():
            if not line.startswith("EXCLUDED"):
                print(line[:3000])
        count = found.count()
        print(f"{name}: {corpus.summary(count)}, {time.time() - start:.0f} s", flush=True)
        bad |= bool(count["mismatched"] or count["unknown"] or count["timed-out"])
    return bad


def report(files):
    """Write coverage/real-grafts.json: the outcomes, and per fault the
    projects on which it would show and Maven agrees with the model."""
    choice, plain, done = json.loads(CHOICE.read_text()), json.loads(UNEDITED.read_text())["noticed"], {}
    for file in files:
        done |= json.loads(Path(file).read_text())
    maven, every, tested, missing = Counter(), {}, {label: set() for label in plain}, []
    for row in choice["grafts"]:
        name = f"{row['fixture']} on {row['project']}"
        if done.get(name, {}).get("stock") != row["stock"]:
            missing.append(name)
            continue
        for session, (outcome, *_) in done[name]["cases"].items():
            every.setdefault(session, Counter())[outcome] += 1
        own = Counter(r[0] for s, r in done[name]["cases"].items() if s.startswith("maven ") and r[0] != "excluded")
        maven += own
        if own.keys() == {"agreed"}:
            for label in row["notices"]:
                tested[label].add(row["project"])
    kinds = Counter((done[n]["status"].get("maven 3.10.3 bf/versioned") or "none").split("/")[0].split(" ")[0] for n in done)
    summary = {
        "faults": {"all": len(plain), "out of reach": dict(Counter(choice["out of reach"].values())),
                   "noticed by an unedited project": sum(map(bool, plain.values())),
                   "noticed by a graft on which Maven agrees with the model": sum(map(bool, tested.values())),
                   "without evidence": sorted(k for k, v in tested.items() if not v and not plain[k] and k not in choice["out of reach"])},
        "grafts": len(choice["grafts"]), "fixtures": len({r["fixture"] for r in choice["grafts"]}),
        "projects": len({r["project"] for r in choice["grafts"]}), "maven cases": dict(maven), "maven 3.10.3 says": dict(kinds),
        "missing": missing, "sessions": {k: dict(v) for k, v in sorted(every.items())},
        "differences": {n: rows for n, row in done.items() if (rows := {s: r for s, r in row["cases"].items() if r[0] not in ("agreed", "excluded")})},
        "rules": {k: {"unedited projects": len(plain[k]), "grafts": len(tested[k])} for k in plain}}
    RESULT.write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k != "rules"}, indent=1))
    return bool(missing or maven.keys() - {"agreed", "timing"})


def main():
    action, *rest = sys.argv[1:] or [""]
    if action == "report" and rest:
        sys.exit(report(rest))
    if action not in ("choose", "check", "unedited") or not rest:
        sys.exit(__doc__)
    store = export.Store(rest[0])
    if action == "check":
        sys.exit(check(store, Path(rest[1]), *rest[2:] or ["0/1"]))
    (choose if action == "choose" else unedited)(store)


if __name__ == "__main__":
    main()
