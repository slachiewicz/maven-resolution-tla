"""Deterministic pseudo-random worlds. The same seed gives the same worlds.

Direct dependencies always declare a scope. Maven's model builder fills an
unset one from dependencyManagement, which is not a Resolver rule.
"""
import random

NAMES = "bcdef"


def one(rng):
    def dep(names, below):
        text = f"{rng.choice(names)}:{rng.choice('12')}"
        roll = rng.random()
        scope = ("runtime" if roll < .25 else "test" if roll < .30 else "provided" if roll < .35 else ""
                 ) if below else ("runtime" if roll < .2 else "test" if roll < .4 else "provided" if roll < .55 else "compile")
        if scope:
            text += f" scope={scope}"
        if rng.random() < .07:
            text += " optional"
        if rng.random() < .12:
            text += f" excl={rng.choice(NAMES)}"
        return text

    direct = [dep([name], False) for name in rng.sample(NAMES, rng.randint(1, 3))]
    poms = {}
    for name in NAMES:
        for version in "12":
            chosen = rng.sample(NAMES, rng.choice((0, 1, 1, 2, 2)))
            poms[f"{name}:{version}"] = [dep([n], True) for n in chosen]
    managed = []
    for name in rng.sample(NAMES, rng.choice((0, 0, 1, 2))):
        text = f"{name}:{rng.choice('12')}"
        if rng.random() < .4:
            text += f" scope={rng.choice(('compile', 'runtime', 'test', 'provided'))}"
        if rng.random() < .2:
            text += f" excl={rng.choice(NAMES)}"
        managed.append(text)
    return {"direct": direct, "managed": managed, "poms": poms}


RANGES = ("[1]", "[2]", "[1,2]", "[2,3]", "[1,3)", "(1,)", "[1,2),[3]")


def rich(rng):
    """Adds ranges, types, wildcard exclusions and relocations to one world."""
    world = one(rng)

    def change(text):
        head, *rest = text.split()
        name = head.partition(":")[0]
        if rng.random() < .25:
            head = f"{name}:{rng.choice(RANGES)}"
        roll = rng.random()
        if roll < .12:
            rest.append("type=test-jar")
        elif roll < .16:
            rest.append("cls=tests")
        elif roll < .19:
            rest.append("type=war")
        elif roll < .22:
            rest.append("type=pom")
        if rng.random() < .04:
            rest = [r for r in rest if not r.startswith("excl=")] + [f"excl={rng.choice(('*', 'g:*', '*:d'))}"]
        return " ".join([head, *rest])

    world["direct"] = [change(t) for t in world["direct"]]
    world["poms"] = {key: {"deps": [change(t) for t in deps]} for key, deps in world["poms"].items()}
    for name in NAMES:
        world["poms"][f"{name}:3"] = {"deps": []}
    # Relocations go to a later name, so that they cannot form a cycle.
    for key, value in world["poms"].items():
        later = NAMES[NAMES.index(key[0]) + 1:]
        if later and rng.random() < .1:
            value["moved"] = f"g:{rng.choice(later)}:{rng.choice('12')}"
    return world


def layered(rng):
    """Like rich, but acyclic and without relocations. Certificate.tla covers it."""
    world = rich(rng)
    rank = lambda text: NAMES.index(text[0])
    world["poms"] = {key: {"deps": [d for d in value["deps"] if rank(d) > rank(key)]}
                     for key, value in world["poms"].items()}
    # The filter thins the graph out, so add edges to later names.
    for key, value in world["poms"].items():
        for name in NAMES[rank(key) + 1:]:
            if rng.random() < .35 and all(d[0] != name for d in value["deps"]):
                value["deps"].append(f"{name}:{rng.choice(('1', '2', '3', *RANGES[2:6]))}")
    return world


COMMANDS = ({}, {"user": {"env": "dev"}}, {"user": {"v": "2", "revision": "1"}, "activate": ["one"]})


def raw(rng):
    """Projects before model building: parents, properties, profiles, BOMs,
    duplicates, unset versions and scopes. The command line is one of three,
    so that worlds can still share a Maven run."""
    imported = "type=pom scope=import"

    def dep(name, versions=("1", "2", "${v}", "${revision}"), scopes=("", "", "", "runtime", "test")):
        scope = rng.choice(scopes)
        return f"{name}:{rng.choice(versions)}" + (f" scope={scope}" if scope else "")

    def some(most):
        return rng.sample(NAMES, rng.randint(0, most))

    def managed(most, boms):
        return ([dep(n, ("1", "2", "${v}"), ("", "", "runtime", "compile", "provided")) for n in some(most)]
                + [f"{b}:1 {imported}" for b in boms if rng.random() < .5])

    def part(most, boms):
        result = {"deps": [dep(n, ("1", "2", "${v}")) for n in some(most)], "managed": managed(most, boms)}
        if rng.random() < .6:
            result["props"] = {"v": rng.choice("12")}
        return result

    def pom(most, boms, parents=()):
        result = part(most, boms)
        result.setdefault("props", {}).setdefault("revision", "2") if rng.random() < .5 else None
        if parents and rng.random() < .6:
            result["parent"] = rng.choice(parents)
        if rng.random() < .5:
            result["profiles"] = [
                {"id": "one", "default": rng.random() < .4, **part(1, ())},
                {"id": "two", "property": rng.choice(("env=dev", "!env", "env")), **part(1, ())}]
        return result

    poms = {"q:1": pom(1, "n"), "p:1": pom(2, "mn", ("q:1",)), "n:1": pom(2, ""), "m:1": pom(2, "n", ("q:1",))}
    # Everything that an expression can miss is defined at the top.
    poms["q:1"]["props"] = {"v": "1", "revision": "1", **poms["q:1"].get("props", {})}
    for name in ("n:1", "m:1", "p:1"):
        if "parent" not in poms[name]:
            poms[name]["props"] = {"v": "2", "revision": "1", **poms[name].get("props", {})}
    for name in NAMES:
        for version in "12":
            item = pom(2, "m", ("p:1", "q:1"))
            if "parent" not in item:
                item["props"] = {"v": rng.choice("12"), "revision": "1", **item.get("props", {})}
            if item["deps"] and rng.random() < .2:
                item["deps"].append(dep(item["deps"][0][0]))
            for known in item["managed"]:
                if "import" not in known and rng.random() < .5 and all(d[0] != known[0] for d in item["deps"]):
                    item["deps"].append(known[0])
            poms[f"{name}:{version}"] = item
    app = pom(1, "", ("p:1",))
    direct, own = app.pop("deps"), app.pop("managed")
    if "parent" not in app:
        app["props"] = {"v": "1", "revision": "1", **app.get("props", {})}
    own += [f"{b}:1 {imported}" for b in rng.sample("mn", rng.randint(0, 2))]
    for name in some(3):
        if all(d[0] != name for d in direct):
            unset = any(d[0] == name for d in own)
            direct.append(name if unset else dep(name))
    return {"app": app, "direct": direct, "managed": own, "poms": poms, **rng.choice(COMMANDS)}


def managed(rng):
    """Management in every POM, for the two dependency managers, with
    exclusions, scopes and optional, and relocations to a later name or to the
    next version of the same one."""
    world = one(rng)

    def rules(most):
        rows = []
        for name in rng.sample(NAMES, rng.randint(0, most)):
            text = f"{name}:{rng.choice('123')}"
            if rng.random() < .3:
                text += f" scope={rng.choice(('compile', 'runtime', 'test', 'provided'))}"
            if rng.random() < .4:
                text += f" excl={rng.choice(NAMES)}"
            if rng.random() < .1:
                text += " optional"
            rows.append(text)
        return rows

    world["managed"] = rules(2)
    world["poms"] = {key: {"deps": deps, "managed": rules(2)} for key, deps in world["poms"].items()}
    for name in NAMES:
        world["poms"][f"{name}:3"] = {"deps": [], "managed": []}
    for key, value in world["poms"].items():
        name, version = key.split(":")
        targets = [f"{n}:{rng.choice('123')}" for n in NAMES[NAMES.index(name) + 1:]]
        if version != "3":
            targets.append(f"{name}:{int(version) + 1}")
        if targets and rng.random() < .15:
            value["moved"] = rng.choice(targets)
    return world


KINDS = {"plain": one, "rich": rich, "layered": layered, "raw": raw, "managed": managed}


def worlds(count, seed, kind="plain"):
    # One generator per world, so that a world does not depend on the count.
    return [KINDS[kind](random.Random(f"{seed}/{n}")) for n in range(count)]


def named(count, seed, kind="plain"):
    """The worlds with their IDs, like raw-1-104."""
    return [dict(w, name=f"{kind}-{seed}-{n}") for n, w in enumerate(worlds(count, seed, kind))]
