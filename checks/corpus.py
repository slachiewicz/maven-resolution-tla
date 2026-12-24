"""Predict classpaths for the corpus and compare them with real Maven.

Each fixture states its POMs and a hand-derived expectation. The model reads
the POMs, never the expectation. Maven reads the same POMs. All three must
agree. Worlds are batched into one reactor per Maven run and are isolated by
groupId, so that they share nothing but the process.

Usage: python3 checks/corpus.py [--modes default|all] [--only NAME] [--model-only]
                                [--generated COUNT] [--seed N]
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import generate

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TLA = Path(os.environ.get("TLA_JAR", ROOT / "tools/tla2tools.jar")).resolve()
EVERYSTATE = Path(os.environ.get(
    "EVERYSTATE", ROOT / "tools/everystate/native/linux-x64/everystate")).resolve()
KINDS = ("compile", "runtime", "test")
TIMEOUT = 500

# Per distribution: home, conflict id sorter, and the collector settings with
# the skipper that the model uses. The first mode is the default.
VERSIONS = {
    "3.9.16": (Path(os.environ.get("MAVEN_3_9", ROOT / "tools/apache-maven-3.9.16")).resolve(), "flat",
               {"bf/true": "ga", "bf/false": "none", "df/false": "none"}),
    "3.10.3": (Path(os.environ.get("MAVEN_3_10", ROOT / "tools/apache-maven-3.10.3")).resolve(), "scc",
               {"bf/versioned": "gav", "bf/versionless": "ga", "bf/false": "none", "df/false": "none"}),
}
SESSIONS = {(version, mode): {"sorter": sorter, "collector": mode[:2], "skipper": skipper}
            for version, (_, sorter, modes) in VERSIONS.items() for mode, skipper in modes.items()}


def dependency(text):
    """Parse 'artifact:version key=value flag'. An empty version is unset."""
    head, *attributes = text.split()
    name, _, version = head.partition(":")
    row = {"a": name, "ver": version, "scope": "", "optional": False, "excl": [], "path": ""}
    for attribute in attributes:
        key, _, value = attribute.partition("=")
        if key not in row:
            raise ValueError(f"Unknown attribute in {text!r}")
        row[key] = value.split(",") if key == "excl" else True if key == "optional" else value
    return row


def world(fixture):
    """The model input. It holds no expectation."""
    rows = lambda items: [dependency(i) if isinstance(i, str) else i for i in items]
    poms = {}
    for key, value in fixture.get("poms", {}).items():
        value = value if isinstance(value, dict) else {"deps": value}
        poms[key] = {"deps": rows(value.get("deps", [])), "managed": rows(value.get("managed", []))}
    result = {"direct": rows(fixture["direct"]), "managed": rows(fixture.get("managed", [])),
              "poms": poms, "files": fixture.get("files", [])}
    # Every coordinate mentioned gets a POM, so that no case fails by omission.
    versions = {}
    for row in result["managed"]:
        versions.setdefault(row["a"], set()).add(row["ver"])
    for row in result["direct"] + [d for p in list(poms.values()) for d in p["deps"] + p["managed"]]:
        for version in {row["ver"]} | versions.get(row["a"], set()):
            if version:
                poms.setdefault(f"{row['a']}:{version}", {"deps": [], "managed": []})
    return result


# -- model ------------------------------------------------------------------

def predict(worlds, engine, work, changed=None):
    """Evaluate the model. `changed' maps a module name to a replacement text."""
    folder = Path(tempfile.mkdtemp(prefix="model-", dir=work))
    for source in (ROOT / "Resolver.tla", HERE / "Predict.tla"):
        (folder / source.name).write_text((changed or {}).get(source.name, source.read_text()))
    (folder / "Predict.cfg").write_text("INIT Init\nNEXT Next\n")
    (folder / "worlds.json").write_text(json.dumps({"worlds": worlds, "sessions": list(SESSIONS.values())}))
    command = ([EVERYSTATE, "Predict.tla"] if engine == "everystate" else
               ["java", "-Xss64m", "-XX:+UseParallelGC", "-cp", TLA, "tlc2.TLC", "Predict.tla"])
    p = subprocess.run(command, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if p.returncode or "No error has been found" not in p.stdout:
        raise RuntimeError(f"{engine} failed\n{p.stdout[-6000:]}")
    rows = json.loads((folder / "predictions.json").read_text())
    return [dict(zip(SESSIONS, row)) for row in rows]


# -- Maven --------------------------------------------------------------------

def add(parent, tag, text=None):
    node = ET.SubElement(parent, tag)
    if text is not None:
        node.text = str(text)
    return node


def add_dependencies(parent, rows, group, files):
    if not rows:
        return
    parent = add(parent, "dependencies")
    for row in rows:
        node = add(parent, "dependency")
        add(node, "groupId", group)
        add(node, "artifactId", row["a"])
        if row["ver"]:
            add(node, "version", row["ver"])
        if row["scope"]:
            add(node, "scope", row["scope"])
        if row["path"]:
            add(node, "systemPath", files / row["path"])
        if row["optional"]:
            add(node, "optional", "true")
        if row["excl"]:
            exclusions = add(node, "exclusions")
            for name in row["excl"]:
                exclusion = add(exclusions, "exclusion")
                add(exclusion, "groupId", group)
                add(exclusion, "artifactId", name)


def pom(group, name, version, deps, managed, files):
    project = ET.Element("project")
    add(project, "modelVersion", "4.0.0")
    add(project, "groupId", group)
    add(project, "artifactId", name)
    add(project, "version", version)
    if managed:
        add_dependencies(add(project, "dependencyManagement"), managed, group, files)
    add_dependencies(project, deps, group, files)
    return ET.tostring(project)


def install(repo, group, name, version, content):
    folder = repo / group / name / version
    folder.mkdir(parents=True)
    (folder / f"{name}-{version}.pom").write_bytes(content)
    return ZipFile(folder / f"{name}-{version}.jar", "w")


def workspace(worlds, home, work):
    """Write a repository, the observer plugin and one module per world."""
    base = Path(tempfile.mkdtemp(prefix="maven-", dir=work))
    repo = base / "repo"
    classpath = os.pathsep.join(map(str, (home / "lib").glob("*.jar")))
    classes = base / "classes"
    classes.mkdir()
    subprocess.run(["javac", "-proc:none", "-nowarn", "-cp", classpath, "-d", classes, HERE / "Observe.java"],
                   check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    with install(repo, "fixture", "observe", "1", pom("fixture", "observe", "1", [], [], base)) as jar:
        for source in classes.rglob("*.class"):
            jar.write(source, source.relative_to(classes))
        jar.write(HERE / "plugin.xml", "META-INF/maven/plugin.xml")
    (base / "settings.xml").write_text("<settings/>")
    root = ET.fromstring(pom("corpus", "all", "1", [], [], base))
    add(root, "packaging", "pom")
    modules = add(root, "modules")
    for number, item in enumerate(worlds):
        group = f"w{number}"
        files = base / "files" / group
        files.mkdir(parents=True)
        for name in item["files"]:
            ZipFile(files / name, "w").close()
        for key, value in item["poms"].items():
            name, version = key.split(":")
            install(repo, group, name, version,
                    pom(group, name, version, value["deps"], value["managed"], files)).close()
        module = base / group
        module.mkdir()
        (module / "pom.xml").write_bytes(pom(group, "app", "1", item["direct"], item["managed"], files))
        add(modules, "module", group)
    (base / "pom.xml").write_bytes(ET.tostring(root))
    return base


FAILURES = [
    ("unresolved", re.compile(r"Could not (?:find|resolve)")),
    ("model-error", re.compile(r"The build could not read|Some problems were encountered while processing the POMs")),
]


def parse(log, count):
    """Return one observation per world, keyed like the model's output."""
    seen, current = {}, None
    for line in log.splitlines():
        line = re.sub(r"^\[\w+\] ", "", line)
        tag, _, rest = line.partition(" ")
        if tag == "BEGIN":
            current = {"status": "incomplete", "dirty": [], "artifacts": [], **{k: [] for k in KINDS}}
            if rest != "corpus":
                seen[int(rest[1:])] = current
        elif tag == "END":
            current["status"] = "ok"
            current = None
        elif current is None:
            failed = re.match(r"Failed to execute goal on project app: .*?w(\d+):app:jar:1", line)
            if failed:
                status = next((s for s, pattern in FAILURES if pattern.search(line)), "unknown failure")
                seen[int(failed[1])] = {"status": status, "message": line}
        elif tag == "CP":
            kind, name = rest.split(" ", 1)
            current[kind].append(name)
        elif tag == "DIRTY":
            path, scope, loop = rest.split()
            current["dirty"].append([path, scope, loop == "true"])
        elif tag == "TRAIL":
            trail = [part.split(":")[1] for part in rest.split()[1:]]
        elif tag == "OBSERVED":
            _, name, version, scope = rest.split(":")
            current["artifacts"].append([name, version, scope, trail])
    return [seen.get(n, {"status": "not observed"}) for n in range(count)]


def observe(base, home, mode, count):
    collector, skipper = mode.split("/")
    env = dict(os.environ, MAVEN_OPTS="-Xmx1500m")
    try:
        p = subprocess.run(
            [home / "bin/mvn", "-B", "-o", "-fae", "-s", "settings.xml", "-gs", "settings.xml",
             f"-Dmaven.repo.local={base / 'repo'}",
             f"-Daether.dependencyCollector.impl={collector}",
             f"-Daether.dependencyCollector.bf.skipper={skipper}", "fixture:observe:1:tree"],
            cwd=base, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return [{"status": "timeout"}] * count
    (base / f"maven-{collector}-{skipper}.log").write_text(p.stdout)
    return parse(p.stdout, count)


# -- comparison -----------------------------------------------------------------

def normalize(prediction):
    """Bring a model record into the shape of an observation."""
    dirty = [[">".join(row["path"]), row["scope"], row["loop"]] for row in prediction["dirty"]]
    return {"status": prediction["status"], "dirty": dirty,
            "artifacts": [[a["a"], a["ver"], a["scope"], a["trail"]] for a in prediction["artifacts"]],
            **{k: prediction[k] for k in KINDS}}


def differences(model, actual):
    if model["status"] != actual["status"]:
        return [f"status: model {model['status']}, Maven {actual['status']} {actual.get('message', '')}"]
    if model["status"] != "ok":
        return []
    return [f"{f}: model {model[f]}, Maven {actual[f]}"
            for f in ("dirty", "artifacts", *KINDS) if model[f] != actual[f]]


def expectation(fixture, version, mode):
    """'expected', or the last override whose words all describe the session."""
    expected = fixture["expected"]
    for words, value in fixture.get("overrides", {}).items():
        if set(words.split()) <= {version, mode, mode[:2]}:
            expected = value
    if isinstance(expected, str):
        return {"status": expected}
    return {"status": "ok", **{k: [n if n.endswith(".jar") else n + ".jar" for n in expected[k].split()]
                               for k in KINDS}}


def unexpected(fixtures, predictions):
    """Differences between the model and the hand-derived expectations."""
    problems = []
    for fixture, prediction in zip(fixtures, predictions):
        for version, mode in SESSIONS:
            wanted, model = expectation(fixture, version, mode), prediction[version, mode]
            wrong = [k for k in wanted if model[k] != wanted[k]]
            if wrong:
                problems.append(f"{fixture['name']} {version} {mode}: " + "; ".join(
                    f"{k} expected {wanted[k]}, model {model[k]}" for k in wrong))
    return problems


def load(only=None):
    fixtures = []
    for path in sorted((ROOT / "corpus").glob("*.json")):
        fixtures += [dict(f, file=path.name) for f in json.loads(path.read_text())]
    names = [f["name"] for f in fixtures]
    if len(set(names)) != len(names):
        raise SystemExit("Fixture names are not unique")
    if only:
        fixtures = [f for f in fixtures if f["name"] in only.split(",")]
        if not fixtures:
            raise SystemExit("Unknown fixture")
    return fixtures


def main():
    options = argparse.ArgumentParser()
    options.add_argument("--modes", choices=("default", "all"), default="all")
    options.add_argument("--only")
    options.add_argument("--model-only", action="store_true")
    options.add_argument("--generated", type=int, default=0)
    options.add_argument("--seed", type=int, default=1)
    options.add_argument("--keep", type=Path, help="existing directory for workspaces and logs")
    args = options.parse_args()
    if args.generated:
        fixtures = [dict(w, name=f"generated-{args.seed}-{n}") for n, w in
                    enumerate(generate.worlds(args.generated, args.seed))]
        if args.only:
            fixtures = [f for f in fixtures if f["name"] in args.only.split(",")]
    else:
        fixtures = load(args.only)
    worlds = [world(f) for f in fixtures]
    problems, timeouts, compared = [], [], 0
    with tempfile.TemporaryDirectory() as scratch:
        work = args.keep.resolve() if args.keep else Path(scratch)
        predictions = predict(worlds, "tlc", work)
        if predict(worlds, "everystate", work) != predictions:
            problems.append("TLC and everystate predict different results")
        print(f"{len(worlds)} worlds predicted by TLC and everystate")
        if not args.generated:
            problems += unexpected(fixtures, predictions)
            print(f"{len(fixtures)} hand-derived expectations checked against the model")
        for version, (home, _, modes) in {} if args.model_only else VERSIONS.items():
            base = workspace(worlds, home, work)
            for mode in list(modes)[:None if args.modes == "all" else 1]:
                actual = observe(base, home, mode, len(worlds))
                bad = 0
                for fixture, prediction, seen in zip(fixtures, predictions, actual):
                    label = f"{fixture['name']} {version} {mode}"
                    if seen["status"] == "timeout":
                        timeouts.append(label)
                        continue
                    compared += 1
                    found = differences(normalize(prediction[version, mode]), seen)
                    if not args.generated and seen["status"] == "ok":
                        wanted = expectation(fixture, version, mode)
                        found += [f"{k}: expected {wanted[k]}, Maven {seen[k]}"
                                  for k in KINDS if k in wanted and wanted[k] != seen[k]]
                    bad += bool(found)
                    problems += [f"{label}: {f}" for f in found]
                print(f"Maven {version} {mode}: {len(worlds)} worlds, {bad} differ")
    print(f"Compared {compared}, timeouts {len(timeouts)}, mismatches {len(problems)}")
    for line in timeouts:
        print("TIMEOUT", line)
    for line in problems:
        print("MISMATCH", line)
    sys.exit(bool(problems or timeouts))


if __name__ == "__main__":
    main()
