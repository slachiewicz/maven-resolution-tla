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


def worlds(count, seed):
    # One generator per world, so that a world does not depend on the count.
    return [one(random.Random(f"{seed}/{n}")) for n in range(count)]
