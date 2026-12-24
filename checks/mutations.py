"""Prove that the checks detect faults in the models.

The first three mutate MavenResolution.tla and must violate SameWinners. The
others mutate Resolver.tla and must break the named fixture's hand-derived
expectation.
"""
import os
from pathlib import Path
import shutil
import tempfile

import corpus
from check import HERE, ROOT, TLA, run


def check_fault(label, before, after, graph="VersionReverse"):
    with tempfile.TemporaryDirectory() as work:
        for name in ("MC_scenario.tla", "Reference.tla"):
            shutil.copy(ROOT / name, work)
        shutil.copy(HERE / "Replay.tla", work)
        model = (ROOT / "MavenResolution.tla").read_text()
        if model.count(before) != 1:
            raise RuntimeError(f"Stale mutation: {label}")
        Path(work, "MavenResolution.tla").write_text(model.replace(before, after))
        Path(work, "Replay.cfg").write_text(f"""CONSTANTS
    GA <- MC_GA
    Ver <- MC_Ver
    Graphs <- {graph}
SPECIFICATION Spec
INVARIANT SameWinners
""")
        original = Path.cwd()
        try:
            os.chdir(work)
            log = run("java", "-cp", TLA, "tlc2.TLC", "Replay.tla", expected=12)
        finally:
            os.chdir(original)
        if "Invariant SameWinners is violated." not in log:
            raise RuntimeError(log)
        print(f"Detected {label}")


# label, text, replacement, fixture that must notice
RESOLVER_FAULTS = [
    ("managed scope derived from the parent", "IF r.mscope THEN r.scope", "IF FALSE THEN r.scope",
     "managed-compile-below-test"),
    ("managed scope keeps the local path", 'IF scope # "" /\\ scope # "system" THEN ""', 'IF FALSE THEN ""',
     "system-managed-back-to-compile"),
    ("management applied to direct dependencies", "far   == depth >= 2", "far   == depth >= 1",
     "managed-scope-leaves-direct-alone"),
    ("missing system file accepted", 'arts[n].file \\notin Elems(w.files)', "FALSE", "system-file-missing"),
    ("system dependency expanded", 'Deps(w, d) == IF d.path # "" \\/', "Deps(w, d) == IF", "system-file-present"),
    ("lost local path allows expansion", 'deps  == IF q.d.path # "" THEN <<>>', "deps  == IF FALSE THEN <<>>",
     "descriptor-hides-system-file"),
    ("system scope not final for the winner", 'IF nodes[winner].scope = "system" THEN "system"',
     'IF FALSE THEN "system"', "system-wins-tie"),
    ("losers still contribute scopes", "=> st.won[nodes[p].key] \\in {0, p})\n\n\\* NearestV",
     "=> TRUE)\n\n\\* NearestV", "losing-parent-does-not-widen"),
    ("2.0.27 sorts cycles like 1.9.27", 'IF session.sorter = "flat" THEN {}', "IF TRUE THEN {}",
     "cycle-hides-wider-scope"),
    ("id without winner drops its nodes", "won[nodes[p].key] \\in {0, p})\n        same",
     "won[nodes[p].key] = p)\n        same", "cycle-id-without-winner"),
    ("df never reuses a child list", "hit  == Deps(w, d) # <<>>", "hit  == FALSE", "cycle-child-list-shared"),
    ("descriptors cached with the local path", "!.path = st.asked[PomId(q.d)]", "!.path = @",
     "system-hides-descriptor"),
    ("versioned skips other versions", 'session.skipper = "ga"', 'session.skipper \\in {"ga", "gav"}',
     "system-hides-descriptor"),
]


def check_resolver_faults():
    fixtures = corpus.load()
    worlds = [corpus.world(f) for f in fixtures]
    model = (ROOT / "Resolver.tla").read_text()
    with tempfile.TemporaryDirectory() as work:
        for label, before, after, name in RESOLVER_FAULTS:
            if model.count(before) != 1:
                raise RuntimeError(f"Stale mutation: {label}")
            faulty = corpus.predict(worlds, "everystate", work, {"Resolver.tla": model.replace(before, after)})
            caught = {p.split()[0] for p in corpus.unexpected(fixtures, faulty)}
            if name not in caught:
                raise RuntimeError(f"{name} did not detect: {label}. Caught by {caught}")
            print(f"Detected {label} ({len(caught)} fixtures)")


if __name__ == "__main__":
    check_fault("dropped child", "Keep(i) == Selected(n, ds[i])",
                r'Keep(i) == Selected(n, ds[i]) /\ ds[i].ga # "k"')
    check_fault("reversed root order", "queue = Children(Root)",
                "queue = <<Children(Root)[2], Children(Root)[1]>>")
    check_fault("provided treated as a leaf", 'IF n.dscope = "system"',
                'IF n.dscope = "provided"', graph="ProvidedFile")
    check_resolver_faults()
