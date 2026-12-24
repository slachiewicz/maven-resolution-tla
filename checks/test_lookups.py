"""Check that the model names what a world lacks: lookups.json of Predict.tla.

Each world lacks something, and the expectation is derived from what Maven
would ask the repository for. The mutations at the end must break it.
"""
from pathlib import Path
import sys
import tempfile

import corpus

BOM = "type=pom scope=import"
# name, reason, world, missing POMs, ranges without metadata
WORLDS = [
    ("complete", "A control: the loser m:2 has a POM.",
     {"direct": ["a:1", "b:1"], "poms": {"a:1": ["m:1"], "b:1": ["m:2"]}}, "", ""),
    ("winner", "A direct dependency.", {"direct": ["a:1"], "absent": ["a:1"]}, "g:a:1", ""),
    ("loser", "The collector reads the descriptor of m:2 before m:1 wins, so the result is ok.",
     {"direct": ["a:1", "b:1"], "poms": {"a:1": ["m:1"], "b:1": ["m:2"]}, "absent": ["m:2"]}, "g:m:2", ""),
    ("parent-of-dependency", "loadPom builds the model of a, which needs its parent.",
     {"direct": ["a:1"], "poms": {"a:1": {"parent": "p:1"}}, "absent": ["p:1"]}, "g:p:1", ""),
    ("bom-of-dependency", "The version of the BOM comes from a property.",
     {"direct": ["a:1"], "poms": {"a:1": {"props": {"v": "7"}, "managed": [f"b:${{v}} {BOM}"]}}}, "g:b:7", ""),
    ("parent-of-project", "", {"app": {"parent": "p:1"}, "direct": [], "absent": ["p:1"]}, "g:p:1", ""),
    ("bom-of-project", "", {"direct": [], "managed": [f"b:1 {BOM}"], "absent": ["b:1"]}, "g:b:1", ""),
    ("parent-of-parent", "p is there and names q.",
     {"direct": ["a:1"], "poms": {"a:1": {"parent": "p:1"}, "p:1": {"parent": "q:1"}}, "absent": ["q:1"]}, "g:q:1", ""),
    ("bom-below-missing-parent", "The property comes from the missing parent, so b cannot be named yet.",
     {"direct": ["a:1"], "poms": {"a:1": {"parent": "p:1", "managed": [f"b:${{v}} {BOM}"]}}, "absent": ["p:1"]}, "g:p:1", ""),
    ("bom-of-bom", "b is there and imports c.",
     {"direct": ["a:1"], "poms": {"a:1": {"managed": [f"b:1 {BOM}"]}, "b:1": {"managed": [f"c:1 {BOM}"]}}, "absent": ["c:1"]},
     "g:c:1", ""),
    ("relocation-target", "", {"direct": ["a:1"], "poms": {"a:1": {"moved": "c:1"}}, "absent": ["c:1"]}, "g:c:1", ""),
    ("parent-of-relocation-target", "loadPom follows the relocation and builds the model of c.",
     {"direct": ["a:1"], "poms": {"a:1": {"moved": "c:1"}, "c:1": {"parent": "p:1"}}, "absent": ["p:1"]}, "g:p:1", ""),
    ("excluded-relocation-target", "The selector drops c only after its descriptor was read.",
     {"direct": ["s:1 excl=c"], "poms": {"s:1": ["a:1"], "a:1": {"moved": "c:1"}}, "absent": ["c:1"]}, "g:c:1", ""),
    ("excluded", "A control: an excluded dependency is never read.",
     {"direct": ["s:1 excl=c"], "poms": {"s:1": ["c:1"]}, "absent": ["c:1"]}, "", ""),
    ("range-without-metadata", "", {"direct": ["a:[1,2]"], "poms": {}}, "", "g:a:jar:[1,2]"),
    ("range-without-one-pom", "Each version that matches is read, not only the highest.",
     {"direct": ["a:[1,2]"], "poms": {"a:2": []}, "metadata": {"a": ["1", "2"]}}, "g:a:1", ""),
    ("one-manager-only", "x:2 is asked for by the transitive manager alone, with the rule of s.",
     {"direct": ["s:1"], "poms": {"s:1": {"deps": ["m:1"], "managed": ["x:2"]}, "m:1": ["x:1"], "x:1": []},
      "absent": ["x:2"]}, "g:x:2", ""),
]
# label, text, replacement, world that must notice
FAULTS = [
    ("losers left out", 'n \\in {x \\in Elems(nodes) : x.d.path = ""}}',
     'n \\in {x \\in Elems(nodes) : x.d.path = "" /\\ \\A y \\in Elems(nodes) : y.key = x.key => Len(y.at) > Len(x.at)'
     " \\/ y.at = x.at \\/ (Len(y.at) = Len(x.at) /\\ y.at[Len(y.at)] > x.at[Len(x.at)])}}", "loser"),
    ("only one session", "each == {Lookups(Input.sessions[n], w)", "each == {Lookups(Reference, w)", "one-manager-only"),
    ("parents left out", "{Coordinates(t) : t \\in Elems(pom.parent)}", "{}", "parent-of-parent"),
    ("imports left out", 'x.type = "pom" /\\ x.scope = "import"', "FALSE", "bom-of-bom"),
    ("relocation targets left out", "(above \\cup targets \\cup Asked", "(above \\cup Asked", "excluded-relocation-target"),
    ("ranges left out", 'x[1] = "no-version"', "FALSE", "range-without-metadata"),
]


def wrong(work, changed=None):
    """The worlds with another diagnosis than expected."""
    found = corpus.lookups([corpus.world(world) for _, _, world, _, _ in WORLDS], work, changed)
    return {name: row for (name, _, _, poms, metadata), row in zip(WORLDS, found)
            if row != {"poms": poms.split(), "metadata": metadata.split()}}


def main():
    texts = {name: (corpus.HERE / name).read_text() for name in ("Predict.tla", "Lookups.tla")}
    with tempfile.TemporaryDirectory() as work:
        problems = wrong(work)
        for name, row in problems.items():
            print(f"MISMATCH {name}: {row}")
        for label, before, after, name in FAULTS:
            if sum(text.count(before) for text in texts.values()) != 1:
                raise RuntimeError(f"Stale mutation: {label}")
            noticed = wrong(work, {name: text.replace(before, after) for name, text in texts.items()})
            if name not in noticed:
                raise RuntimeError(f"{name} did not detect: {label}")
            print(f"Detected {label} by {', '.join(noticed)}")
    print(f"{len(WORLDS)} worlds, {len(problems)} mismatches, {len(FAULTS)} mutations detected")
    sys.exit(bool(problems))


if __name__ == "__main__":
    main()
