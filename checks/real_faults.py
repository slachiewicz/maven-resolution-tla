"""Plant faults in the model and see whether the real projects notice.

Usage: python3 checks/real_faults.py CACHE

Every compared project of the run set that has a dependency is run with each
fault, in the default session of Maven 3.10.3. A project without the feature
cannot notice. Each fault must be noticed by some project, and each stratum
must notice some fault. The recorded output is real/faults.txt.
"""
from collections import Counter
import json
from pathlib import Path
import sys
import tempfile

import corpus
import real
import real_export as export

SESSION = "maven 3.10.3 bf/versioned"
FAULTS = [
    ("optional is transitive", "~d.optional /\\ d.scope", "TRUE /\\ d.scope"),
    ("test scope is transitive", 'd.scope \\notin {"test", "provided"}', 'd.scope \\notin {"provided"}'),
    ("exclusions ignored", "/\\ \\A x \\in ctx.excl : ~Matches(x, d)", "/\\ TRUE"),
    ("managed versions ignored", 'IF far /\\ ~keep THEN Rule(mgr, "ver", key, above) ELSE ""', '""'),
]


def main():
    store, model = export.Store(sys.argv[1]), (corpus.ROOT / "Resolver.tla").read_text()
    rows = json.loads((corpus.ROOT / "coverage/real.json").read_text())["funnel"]["projects"]
    noticed, runs = Counter(), Counter()
    for r in [r for r in rows if r.get("result") == "classpath"]:
        name, lock = r["project"], real.locks()[r["project"]]
        for label, before, after in FAULTS:
            if model.count(before) != 1:
                raise RuntimeError(f"Stale fault: {label}")
            with tempfile.TemporaryDirectory() as work:
                found, _ = corpus.check([{"name": name, "world": {**export.rebuild(lock, store), "real": name}}], "default", Path(work),
                                        changed={"Resolver.tla": model.replace(before, after)}, only=SESSION, limits={"tlc": real.engine("tlc")})
            outcome = found.cases[SESSION][name][0]
            runs[r["stratum"]] += 1
            noticed.update([label, r["stratum"]] if outcome == "mismatched" else [])
            print(f"{r['rank']} {name} ({r['stratum']}): {label}: {'noticed' if outcome == 'mismatched' else outcome}", flush=True)
    for label, *_ in FAULTS:
        print(f"{label}: noticed by {noticed[label]} projects")
    for stratum, count in runs.items():
        print(f"{stratum}: {noticed[stratum]} of {count} runs noticed a fault")
    sys.exit(not all(noticed[x] for x in [*(f[0] for f in FAULTS), *runs]))


if __name__ == "__main__":
    main()
