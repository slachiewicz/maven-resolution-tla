"""Run the bounded configurations on TLC and everystate and compare them.

TLC is the reference. A difference in exit code, violated property, generated
or distinct state count, or queue length fails the run.
"""
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
TLA = Path(os.environ.get("TLA_JAR", ROOT / "tools/tla2tools.jar")).resolve()
EVERYSTATE = Path(os.environ.get(
    "EVERYSTATE", ROOT / "tools/everystate/native/linux-x64/everystate")).resolve()

# configuration, module, expected exit code
SUITE = [
    ("MC_scenario", "MC_scenario", 0),
    ("MC_gotcha", "MC_scenario", 12),
    ("MC_small", "MC_small", 0),
    ("MC_reference", "MC_reference", 0),
    ("MC_conflicts", "MC_conflicts", 0),
    ("MC_scopes", "MC_scopes", 0),
    ("MC_pipeline", "MC_pipeline", 0),
    ("MC_pipeline_conflicts", "MC_pipeline_conflicts", 0),
]
COUNTS = re.compile(r"(\d+) states generated, (\d+) distinct states found, (\d+) states left on queue")


def outcome(command):
    start = time.monotonic()
    p = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    counts = COUNTS.findall(p.stdout)
    if not counts:
        raise RuntimeError(f"{command} reported no state counts\n{p.stdout}")
    violated = re.findall(r"Invariant (\w+) is violated|Temporal properties were (violated)", p.stdout)
    return (p.returncode, violated, tuple(map(int, counts[-1]))), time.monotonic() - start


def main():
    failed = False
    for config, module, expected in SUITE:
        tlc, slow = outcome(["java", "-XX:+UseParallelGC", "-cp", str(TLA), "tlc2.TLC", "-noGenerateSpecTE",
                             "-metadir", f"states/{config}", "-config", config + ".cfg", module + ".tla"])
        every, fast = outcome([str(EVERYSTATE), "-workers", "auto", "-config", config + ".cfg", module + ".tla"])
        agree = tlc == every
        good = agree and tlc[0] == expected
        failed |= not good
        print(f"{config}: exit {tlc[0]} (expected {expected}), generated/distinct/queue {tlc[2]},"
              f" TLC {slow:.1f}s, everystate {fast:.2f}s, {'agree' if agree else f'DISAGREE {every}'}")
    sys.exit(failed)


if __name__ == "__main__":
    main()
