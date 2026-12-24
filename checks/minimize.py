"""Reduce a world on which the model and Maven, or the harness, differ.

Usage: python3 checks/minimize.py WORLD SESSION [--model DIR]

WORLD is the name of a fixture or the ID of a generated world, SESSION is
named as in the output of corpus.py, like "harness 3.9.16 bf/true/transitive".
Expectations are ignored. Parts of the world are removed as long as the same
field still differs, until no single part can go. The result is printed as an
entry for corpus/regressions.json. --model takes the models from another
checkout, to reproduce a difference that has been corrected since.
"""
import argparse
import json
from pathlib import Path
import re
import tempfile

import corpus
import generate
import shards

MODELS = ("Resolver.tla", "Versions.tla", "Certificate.tla", "Effective.tla", "checks/Predict.tla")
EXPECTATIONS = ("why", "file", "origin", "expected", "transitive", "overrides")


def parts(value, path=()):
    """The paths of everything that can be removed: entries, and all words of
    a dependency but the first."""
    if isinstance(value, str):
        yield from ((*path, n) for n in range(1, len(value.split())))
    elif isinstance(value, (dict, list)):
        for key in value if isinstance(value, dict) else range(len(value)):
            yield (*path, key)
            yield from parts(value[key], (*path, key))


def without(value, path):
    head, *rest = path
    if isinstance(value, str):
        return " ".join(w for n, w in enumerate(value.split()) if n != head)
    value = value.copy()
    if rest:
        value[head] = without(value[head], rest)
    else:
        del value[head]
    return value


def without_all(value, paths):
    paths = [p for p in paths if not any(p[:n] in paths for n in range(1, len(p)))]
    # Later entries first, so that the numbers of the others stay valid.
    for path in sorted(paths, key=lambda p: [(isinstance(s, int), s if isinstance(s, int) else 0, str(s)) for s in p], reverse=True):
        value = without(value, path)
    return value


def field(notes):
    """What differs first, without the coordinates in a status."""
    first = min(notes, key=lambda note: not note.startswith(("status", "artifacts")))
    return re.sub(r"[\w.${}-]+(:[^\s,/]+)+", "X", first) if first.startswith("status") else first.split(":")[0]


def differing(candidates, session, changed):
    """The notes per candidate that differs in the session."""
    usable = []
    for number, candidate in enumerate(candidates):
        try:
            corpus.world(candidate)
        except (KeyError, ValueError, TypeError, AttributeError, IndexError):
            continue
        usable.append(dict(candidate, name=str(number)))
    if not usable:
        return {}
    with tempfile.TemporaryDirectory() as work:
        results, _ = corpus.check(usable, "all", Path(work), changed=changed, only=session)
    return {int(name): notes for name, (outcome, *notes) in results.cases[session].items() if outcome == "mismatched"}


def minimize(world, session, changed=None):
    first = differing([world], session, changed)
    if not first:
        raise SystemExit("The model agrees with this world in this session")
    target, notes = field(first[0]), first[0]
    while True:
        paths = list(parts(world))
        found = differing([without(world, p) for p in paths], session, changed)
        good = [p for n, p in enumerate(paths) if n in found and field(found[n]) == target]
        print(f"{len(json.dumps(world))} characters, {len(good)} of {len(paths)} parts can go", flush=True)
        if not good:
            return world, notes
        # Try the largest parts together: all, half of them, and so on to one.
        good.sort(key=lambda p: len(json.dumps(without(world, p))))
        sizes = sorted({max(1, len(good) >> n) for n in range(len(good).bit_length())}, reverse=True)
        tries = [without_all(world, good[:size]) for size in sizes]
        found = differing(tries, session, changed)
        best = next(n for n in range(len(tries)) if n in found and field(found[n]) == target)
        world, notes = tries[best], found[best]


def main():
    options = argparse.ArgumentParser()
    options.add_argument("world")
    options.add_argument("session", choices=[s for s in corpus.sessions("all") if " " in s])
    options.add_argument("--model", type=Path)
    args = options.parse_args()
    generated = re.fullmatch(rf"({'|'.join(generate.KINDS)})-(\d+)-(\d+)", args.world)
    whole = (generate.named(int(generated[3]) + 1, int(generated[2]), generated[1])[-1] if generated
             else corpus.load(args.world)[0])
    changed = {Path(m).name: (args.model / m).read_text() for m in MODELS} if args.model else None
    start = {k: v for k, v in whole.items() if k not in ("name", *EXPECTATIONS)}
    world, notes = minimize(start, args.session, changed)
    origin = {"world": args.world, "digest": shards.digest(whole), "session": args.session, "differences": notes}
    print(json.dumps({"name": "", "why": "", **world, "origin": origin}))


if __name__ == "__main__":
    main()
