"""Prove the independent winner check detects collector faults."""
import os
from pathlib import Path
import shutil
import tempfile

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


if __name__ == "__main__":
    check_fault("dropped child", "Keep(i) == Selected(n, ds[i])",
                r'Keep(i) == Selected(n, ds[i]) /\ ds[i].ga # "k"')
    check_fault("reversed root order", "queue = Children(Root)",
                "queue = <<Children(Root)[2], Children(Root)[1]>>")
    check_fault("provided treated as a leaf", 'IF n.dscope = "system"',
                'IF n.dscope = "provided"', graph="ProvidedFile")
