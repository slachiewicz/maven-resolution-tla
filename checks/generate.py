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


def worlds(count, seed, kind="plain"):
    # One generator per world, so that a world does not depend on the count.
    build = {"plain": one, "rich": rich, "layered": layered}[kind]
    return [build(random.Random(f"{seed}/{n}")) for n in range(count)]
