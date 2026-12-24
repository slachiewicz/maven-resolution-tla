"""Predict classpaths for the corpus and compare them with real Maven.

Each fixture states its POMs and a hand-derived expectation. The model reads
the POMs, never the expectation. Maven reads the same POMs. All three must
agree. Worlds are batched into one reactor per Maven run and are isolated by
groupId, so that they share nothing but the process.

Usage: python3 checks/corpus.py [--modes default|all] [--only NAME] [--model-only]
                                [--generated COUNT] [--seed N] [--kind plain|rich|layered|raw]
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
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
import versions

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TLA = Path(os.environ.get("TLA_JAR", ROOT / "tools/tla2tools.jar")).resolve()
EVERYSTATE = Path(os.environ.get(
    "EVERYSTATE", ROOT / "tools/everystate/native/linux-x64/everystate")).resolve()
KINDS = ("compile", "runtime", "test")
TIMEOUT = 500

# Per distribution: home, Resolver generation, and the collector settings
# with the skipper that the model uses. The first mode is the default.
VERSIONS = {
    "3.9.16": (Path(os.environ.get("MAVEN_3_9", ROOT / "tools/apache-maven-3.9.16")).resolve(), 1,
               {"bf/true": "ga", "bf/false": "none", "df/false": "none"}),
    "3.10.3": (Path(os.environ.get("MAVEN_3_10", ROOT / "tools/apache-maven-3.10.3")).resolve(), 2,
               {"bf/versioned": "gav", "bf/versionless": "ga", "bf/false": "none", "df/false": "none"}),
}
TIMINGS = ("late", "early", "last")
SESSIONS = {(version, mode, timing): {"resolver": resolver, "collector": mode[:2], "skipper": skipper, "timing": timing}
            for version, (_, resolver, modes) in VERSIONS.items() for mode, skipper in modes.items()
            for timing in TIMINGS}
GROUP = "g"
# File names for the types that the fixtures use: extension and classifier.
TYPES = {"ejb": ("jar", ""), "ejb-client": ("jar", "client"), "test-jar": ("jar", "tests"),
         "javadoc": ("jar", "javadoc"), "java-source": ("jar", "sources"), "maven-plugin": ("jar", "")}


def coordinates(text):
    """'artifact', 'artifact:version' or 'group:artifact:version'."""
    parts = text.split(":")
    if len(parts) == 3:
        return parts
    return [GROUP, parts[0], parts[1] if len(parts) > 1 else ""]


def pattern(text):
    """An exclusion, 'artifact' or 'group:artifact'. '*' alone excludes all."""
    group, _, name = ("*:*" if text == "*" else text if ":" in text else f"{GROUP}:{text}").partition(":")
    return {"g": group, "a": name}


def dependency(text):
    """Parse 'coordinates key=value flag'. An empty version is unset."""
    head, *attributes = text.split()
    group, name, version = coordinates(head)
    row = {"g": group, "a": name, "type": "", "cls": "", "ver": version, "scope": "", "optional": False,
           "excl": [], "path": ""}
    for attribute in attributes:
        key, _, value = attribute.partition("=")
        if key not in row:
            raise ValueError(f"Unknown attribute in {text!r}")
        row[key] = [pattern(v) for v in value.split(",")] if key == "excl" else True if key == "optional" else value
    return row


def raw_pom(value, group, name, version):
    """The declarations of one POM. A list is short for its dependencies."""
    value = value if isinstance(value, dict) else {"deps": value}
    place = lambda text: [dict(zip(("g", "a", "ver"), coordinates(text)))] if text else []
    rows = lambda key, source: [dependency(i) for i in source.get(key, [])]
    profiles = []
    for profile in value.get("profiles", []):
        test, _, wanted = profile.get("property", "").partition("=")
        profiles.append({"id": profile["id"], "default": profile.get("default", False),
                         "property": [{"name": test, "value": wanted}] if test else [],
                         "deps": rows("deps", profile), "managed": rows("managed", profile),
                         "props": profile.get("props", {})})
    return {"g": group, "a": name, "ver": value.get("version", version), "parent": place(value.get("parent")),
            "props": value.get("props", {}), "deps": rows("deps", value), "managed": rows("managed", value),
            "moved": place(value.get("moved")), "profiles": profiles}


def world(fixture):
    """The model input: raw POMs and the command line, without expectation."""
    def table(key):
        return {":".join(coordinates(k)): raw_pom(v, *coordinates(k)) for k, v in fixture.get(key, {}).items()}

    poms, modules = table("poms"), table("modules")
    app = raw_pom({**fixture.get("app", {}), "deps": fixture["direct"], "managed": fixture.get("managed", [])},
                  GROUP, "app", "1")
    active = fixture.get("activate", [])
    result = {"app": app, "poms": poms, "modules": modules, "files": fixture.get("files", []),
              "user": fixture.get("user", {}), "on": [i for i in active if i[0] != "!"],
              "off": [i[1:] for i in active if i[0] == "!"]}
    every = [d for p in [app, *poms.values(), *modules.values()] for part in [p, *p["profiles"]]
             for d in part["deps"] + part["managed"]]
    # Every literal version mentioned gets a POM, so that no case fails by
    # omission. So does the version of an exact range like [1]. Other ranges
    # and versions with expressions only find what the fixture lists.
    managed = {}
    for row in app["managed"]:
        managed.setdefault((row["g"], row["a"]), set()).add(row["ver"])
    mentioned = [(d["g"], d["a"], v) for d in every for v in {d["ver"]} | managed.get((d["g"], d["a"]), set())]
    mentioned += [(t["g"], t["a"], t["ver"]) for p in [app, *poms.values()] for t in p["moved"] + p["parent"]]
    for group, name, version in mentioned:
        ranges = versions.constraint(version)
        if ranges and len(ranges) == 1 and ranges[0]["low"] == ranges[0]["high"] != []:
            version, ranges = ranges[0]["text"], None
        key = f"{group}:{name}:{version}"
        if version and ranges is None and "${" not in key and key not in modules:
            poms.setdefault(key, raw_pom([], group, name, version))
    for key in fixture.get("absent", []):
        poms.pop(":".join(coordinates(key)), None)
    available = {}
    for key in poms:
        group, name, version = key.split(":")
        available.setdefault(f"{group}:{name}", []).append(version)
    result["available"] = {k: fixture.get("metadata", {}).get(k.split(":")[1], v) for k, v in available.items()}
    values = {v for p in [app, *poms.values()] for part in [p, *p["profiles"]] for v in part["props"].values()}
    texts = {d["ver"] for d in every} | {k.split(":")[2] for k in [*poms, *modules]} | values
    texts = {t for t in texts | set(result["user"].values()) if t and "${" not in t}
    result["ranges"] = {t: versions.constraint(t) for t in texts if versions.constraint(t) is not None}
    exact = {r["text"] for c in result["ranges"].values() for r in c if r["text"]}
    result["items"] = {t: versions.items(t) for t in (texts | exact) - set(result["ranges"])}
    return result


# -- model ------------------------------------------------------------------

def predict_part(worlds, engine, work, changed):
    folder = Path(tempfile.mkdtemp(prefix="model-", dir=work))
    for source in (ROOT / "Resolver.tla", ROOT / "Versions.tla", ROOT / "Certificate.tla", ROOT / "Effective.tla", HERE / "Predict.tla"):
        (folder / source.name).write_text((changed or {}).get(source.name, source.read_text()))
    (folder / "Predict.cfg").write_text("INIT Init\nNEXT Next\n")
    (folder / "worlds.json").write_text(json.dumps({"worlds": worlds, "sessions": list(SESSIONS.values())}))
    command = ([EVERYSTATE, "Predict.tla"] if engine == "everystate" else
               ["java", "-Xss64m", "-XX:+UseParallelGC", "-cp", TLA, "tlc2.TLC", "Predict.tla"])
    p = subprocess.run(command, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if p.returncode or "No error has been found" not in p.stdout:
        raise RuntimeError(f"{engine} failed\n{p.stdout[-6000:]}")
    predictions = []
    certificates = json.loads((folder / "certificates.json").read_text())
    for row, certificate in zip(json.loads((folder / "predictions.json").read_text()), certificates):
        results = dict(zip(SESSIONS, row))
        for version, mode, timing in SESSIONS:
            if not results[version, mode, timing]:
                results[version, mode, timing] = results[version, mode, "late"]
        results["certificate"] = certificate
        predictions.append(results)
    return predictions


def predict(worlds, engine, work, changed=None):
    """Evaluate the model. `changed' maps a module name to a replacement text."""
    size = max(20, -(-len(worlds) // (os.cpu_count() or 1)))
    parts = [worlds[n:n + size] for n in range(0, len(worlds), size)]
    with ThreadPoolExecutor() as pool:
        return [p for part in pool.map(lambda w: predict_part(w, engine, work, changed), parts) for p in part]


# -- Maven --------------------------------------------------------------------

def add(parent, tag, text=None):
    node = ET.SubElement(parent, tag)
    if text is not None:
        node.text = str(text)
    return node


def group_id(world_id, group):
    return "*" if group == "*" else world_id if group == GROUP else f"{world_id}.{group}"


def add_dependencies(parent, rows, group, files):
    if not rows:
        return
    parent = add(parent, "dependencies")
    for row in rows:
        node = add(parent, "dependency")
        add(node, "groupId", group_id(group, row["g"]))
        add(node, "artifactId", row["a"])
        for tag, key in (("version", "ver"), ("type", "type"), ("classifier", "cls"), ("scope", "scope")):
            if row[key]:
                add(node, tag, row[key])
        if row["path"]:
            add(node, "systemPath", files / row["path"])
        if row["optional"]:
            add(node, "optional", "true")
        if row["excl"]:
            exclusions = add(node, "exclusions")
            for item in row["excl"]:
                exclusion = add(exclusions, "exclusion")
                add(exclusion, "groupId", group_id(group, item["g"]))
                add(exclusion, "artifactId", item["a"])


def pom(world_id, raw, files, packaging="", parent_path=""):
    project = ET.Element("project")
    add(project, "modelVersion", "4.0.0")
    for to in raw["parent"]:
        parent = add(project, "parent")
        add(parent, "groupId", group_id(world_id, to["g"]))
        add(parent, "artifactId", to["a"])
        add(parent, "version", to["ver"])
        add(parent, "relativePath", parent_path)
    add(project, "groupId", group_id(world_id, raw["g"]))
    add(project, "artifactId", raw["a"])
    if raw["ver"]:
        add(project, "version", raw["ver"])
    if packaging:
        add(project, "packaging", packaging)
    for to in raw["moved"]:
        relocation = add(add(project, "distributionManagement"), "relocation")
        add(relocation, "groupId", group_id(world_id, to["g"]))
        for tag, key in (("artifactId", "a"), ("version", "ver")):
            if to[key]:
                add(relocation, tag, to[key])

    def content(node, part):
        if part["props"]:
            properties = add(node, "properties")
            for name, value in part["props"].items():
                add(properties, name, value)
        if part["managed"]:
            add_dependencies(add(node, "dependencyManagement"), part["managed"], world_id, files)
        add_dependencies(node, part["deps"], world_id, files)

    content(project, raw)
    profiles = add(project, "profiles") if raw["profiles"] else None
    for item in raw["profiles"]:
        profile = add(profiles, "profile")
        add(profile, "id", item["id"])
        activation = add(profile, "activation")
        if item["default"]:
            add(activation, "activeByDefault", "true")
        for test in item["property"]:
            node = add(activation, "property")
            add(node, "name", test["name"])
            if test["value"]:
                add(node, "value", test["value"])
        content(profile, item)
    return ET.tostring(project)


def install(repo, group, name, version, content, variants=()):
    """Write a POM and the main jar, which is returned open, and other files."""
    folder = repo / group.replace(".", "/") / name / version
    folder.mkdir(parents=True)
    (folder / f"{name}-{version}.pom").write_bytes(content)
    for extension, classifier in variants:
        suffix = f"-{classifier}" if classifier else ""
        if (extension, classifier) not in (("jar", ""), ("pom", "")):
            ZipFile(folder / f"{name}-{version}{suffix}.{extension}", "w").close()
    return ZipFile(folder / f"{name}-{version}.jar", "w")


def publish(repo, group, item, files):
    """The repository of one world, with metadata for its version ranges.
    Returns the POMs that are used as parents."""
    raws = [item["app"], *item["poms"].values(), *item["modules"].values()]
    variants = set()
    for row in [d for p in raws for part in [p, *p["profiles"]] for d in part["deps"] + part["managed"]]:
        extension, classifier = TYPES.get(row["type"], (row["type"] or "jar", ""))
        variants.add((extension, row["cls"] or classifier))
    parents = {f"{t['g']}:{t['a']}:{t['ver']}" for p in raws for t in p["parent"]}
    for key, value in item["poms"].items():
        own, name, version = key.split(":")
        install(repo, group_id(group, own), name, version,
                pom(group, value, files, "pom" if key in parents else ""), variants).close()
    # A reactor module needs its jar in the repository, since nothing is built.
    for key in item["modules"].keys() - item["poms"].keys():
        own, name, version = key.split(":")
        install(repo, group_id(group, own), name, version,
                pom(group, raw_pom([], own, name, version), files), variants).close()
    for key, known in item["available"].items():
        own, name = key.split(":")
        metadata = ET.Element("metadata")
        add(metadata, "groupId", group_id(group, own))
        add(metadata, "artifactId", name)
        listed = add(add(metadata, "versioning"), "versions")
        for version in known:
            add(listed, "version", version)
        folder = repo / group_id(group, own).replace(".", "/") / name
        (folder / "maven-metadata-local.xml").write_bytes(ET.tostring(metadata))
    return parents


def workspace(worlds, home, work, alone=()):
    """Write a repository, the observer plugin and one module per world."""
    base = Path(tempfile.mkdtemp(prefix="maven-", dir=work))
    repo = base / "repo"
    classpath = os.pathsep.join(map(str, (home / "lib").glob("*.jar")))
    classes = base / "classes"
    classes.mkdir()
    subprocess.run(["javac", "-proc:none", "-nowarn", "-cp", classpath, "-d", classes, HERE / "Observe.java"],
                   check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    with install(repo, "fixture", "observe", "1", pom("fixture", raw_pom([], GROUP, "observe", "1"), base)) as jar:
        for source in classes.rglob("*.class"):
            jar.write(source, source.relative_to(classes))
        jar.write(HERE / "plugin.xml", "META-INF/maven/plugin.xml")
    (base / "settings.xml").write_text("<settings/>")
    root = ET.fromstring(pom("corpus", raw_pom([], GROUP, "all", "1"), base, "pom"))
    modules = add(root, "modules")
    for number, item in enumerate(worlds):
        group = f"w{number}"
        files = base / "files" / group
        files.mkdir(parents=True)
        for name in item["files"]:
            ZipFile(files / name, "w").close()
        parents = publish(repo, group, item, files)
        module = base / group
        module.mkdir()
        # A parent in the same reactor is found by its path.
        relative = lambda raw: next((f"../{t['a']}" for t in raw["parent"]
                                     if f"{t['g']}:{t['a']}:{t['ver']}" in item["modules"]), "")
        content = pom(group, item["app"], files, parent_path=relative(item["app"]))
        if item["modules"]:
            reactor = ET.fromstring(pom(group, raw_pom([], GROUP, "reactor", "1"), files, "pom"))
            children = add(reactor, "modules")
            for name, text in [("app", content)] + [
                    (raw["a"], pom(group, raw, files, "pom" if key in parents else "", relative(raw)))
                    for key, raw in item["modules"].items()]:
                add(children, "module", name)
                (module / name).mkdir()
                (module / name / "pom.xml").write_bytes(text)
            content = ET.tostring(reactor)
        (module / "pom.xml").write_bytes(content)
        if number not in alone:
            add(modules, "module", group)
    (base / "pom.xml").write_bytes(ET.tostring(root))
    return base


FAILURES = [
    ("no-version", re.compile(r"No versions available")),
    ("version-conflict", re.compile(r"Could not resolve version conflict")),
    ("bad-descriptor", re.compile(r"Failed to read artifact descriptor")),
    ("missing", re.compile(r"Cannot access central \(\S+\) in offline mode and the artifact")),
    ("unresolved", re.compile(r"Could not find artifact \S+ at specified path")),
]

# Messages of DefaultModelBuilder and DefaultModelValidator, by the names that
# Effective.tla uses. Any other message counts as unknown, which the model
# never predicts.
CAUSES = [
    ("parent", re.compile(r"Non-resolvable parent POM for ")),
    ("import", re.compile(r"Non-resolvable import POM: ")),
    ("import-cycle", re.compile(r"The dependencies of type=pom and with scope=import form a cycle: ")),
    ("duplicate", re.compile(r"'(profiles\.profile\[[^]]*\]\.)?(dependencyManagement\.)?dependencies\.dependency\."
                             r"\(groupId:artifactId:type:classifier\)' must be unique: ")),
    ("invalid", re.compile(r"'dependencies\.dependency\.version' for \S+ (is missing\.|must be a valid version but is '.*\$\{)")),
    ("invalid", re.compile(r"'(dependencyManagement\.)?dependencies\.dependency\.systemPath' for \S+ (is missing\.|must be omitted\.)")),
]


WORLD = re.compile(r"(?<![\w-])w(\d+)(?=[:./])")


def model_errors(log, world):
    """The causes for the app of one world, from the summary that ends a build
    with invalid POMs. Maven reads the model of every module, so one invalid
    POM fails all worlds of a reactor. A cause counts only if the project, its
    file and every artifact in the message belong to this world. The model
    does not predict errors of other modules of the world."""
    causes, blamed, own = set(), set(), False
    for line in log.splitlines():
        line = re.sub(r"^\[\w+\] ", "", line)
        if re.match(r"  The project \S+ \(.*\) has \d+ errors?$", line):
            worlds = {int(n) for n in WORLD.findall(line)}
            own = worlds == {world} and re.match(rf"  The project w{world}:app:", line)
            if not own:
                blamed.add(line.split()[2])
        elif not line.startswith("    "):
            own = False
        elif own:
            message = line.strip()
            foreign = {int(n) for n in WORLD.findall(message)} - {world}
            causes.add(f"foreign ({message})" if foreign else
                       next((name for name, known in CAUSES if known.match(message)), f"unknown ({message})"))
    return causes or {"none of its own, but " + " ".join(sorted(blamed))}


def model_error(causes):
    return "model-error/" + ",".join(sorted(causes))


def parse(log, count):
    """Return one observation per world, keyed like the model's output."""
    seen, current, failed = {}, None, None
    for line in log.splitlines():
        line = re.sub(r"^\[\w+\] ", "", line)
        tag, _, rest = line.partition(" ")
        failure = re.match(r"Failed to execute goal on project app: .*?w(\d+):app:jar:1", line)
        if tag == "BEGIN":
            current = {"status": "incomplete", "dirty": [], "artifacts": [], "effective": [], "management": [],
                       **{k: [] for k in KINDS}}
            group, name = rest.split(":")
            if name == "app":
                seen[int(group[1:])] = current
        elif tag == "END":
            current["status"] = "ok"
            current = None
        elif failure:
            failed = seen[int(failure[1])] = {"message": line}
        elif failed:
            # The cause follows on its own lines, up to the help reference.
            failed["message"] += " " + line.strip()
            failed["status"] = next((s for s, pattern in FAILURES if pattern.search(failed["message"])),
                                    "unknown failure")
            if "[Help" in line:
                failed = None
        elif current is None:
            continue
        elif tag == "CP":
            kind, name = rest.split(" ", 1)
            current[kind].append(name)
        elif tag in ("EFFECTIVE", "MANAGEMENT"):
            world_id, *fields = rest.split("|")
            current[tag.lower()].append([world_id.partition(".")[2] or GROUP, *fields])
        elif tag == "DIRTY":
            path, scope, loop = rest.split()
            current["dirty"].append([path, scope, loop == "true"])
        elif tag == "ARTIFACT":
            world_id, name, version, extension, classifier, scope, *trail = rest.split("|")
            group = world_id.partition(".")[2] or GROUP
            current["artifacts"].append([group, name, version, extension, classifier, scope,
                                         [part.split(":")[1] for part in trail[0].split()[1:]]])
    return [seen.get(n, {"status": "not observed"}) for n in range(count)]


def read(log, count, members):
    """The observations of one Maven run with these worlds."""
    result = dict(enumerate(parse(log, count)))
    if len(members) == 1 and "java.lang.StackOverflowError" in log:
        result[members[0]] = {"status": "endless"}
    elif "Some problems were encountered while processing the POMs" in log or "ProjectBuildingException" in log:
        result.update({n: {"status": model_error(model_errors(log, n))}
                       for n in members if result[n]["status"] == "not observed"})
    return result


def maven(base, home, mode, item, target):
    collector, skipper = mode.split("/")
    env = dict(os.environ, MAVEN_OPTS="-Xmx1500m")
    active = item["on"] + ["!" + i for i in item["off"]]
    p = subprocess.run(
        [home / "bin/mvn", "-B", "-o", "-fae", "-s", "settings.xml", "-gs", "settings.xml", *target,
         *[f"-D{k}={v}" for k, v in item["user"].items()], *(["-P" + ",".join(active)] if active else []),
         f"-Dmaven.repo.local={base / 'repo'}",
         f"-Daether.dependencyCollector.impl={collector}",
         f"-Daether.dependencyCollector.bf.skipper={skipper}", "fixture:observe:1:tree"],
        cwd=base, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=TIMEOUT)
    with open(base / f"maven-{collector}-{skipper}.log", "a") as log:
        log.write(p.stdout)
    return p.stdout


def observe(base, home, mode, worlds, alone=()):
    """Run worlds with the same command line in one reactor. A world runs on
    its own if it has a reactor itself, or if it would stop the others."""
    seen = [{"status": "not observed"}] * len(worlds)
    batches = {}
    for n, item in enumerate(worlds):
        key = n if n in alone else json.dumps([item["user"], item["on"], item["off"]])
        batches.setdefault(key, []).append(n)
    for members in batches.values():
        single = members[0] in alone
        target = ["-f", f"w{members[0]}/pom.xml"] if single else ["-pl", ",".join(f"w{n}" for n in members)]
        try:
            log = maven(base, home, mode, worlds[members[0]], target)
        except subprocess.TimeoutExpired:
            result = {n: {"status": "timeout"} for n in members}
        else:
            result = read(log, len(worlds), members)
        for n in members:
            seen[n] = result[n]
    return seen


# -- comparison -----------------------------------------------------------------

def status(prediction):
    """A model error includes its causes, like model-error/duplicate,parent."""
    return model_error(prediction["errors"]) if prediction["status"] == "model-error" else prediction["status"]


def normalize(prediction):
    """Bring a model record into the shape of an observation."""
    dirty = [[">".join(row["path"]), row["scope"], row["loop"]] for row in prediction["dirty"]]
    entry = lambda d: [d["g"], d["a"], d["type"] or "jar", d["cls"], d["ver"], d["scope"], Path(d["path"]).name,
                       ",".join(sorted(f"{x['g']}:{x['a']}" for x in d["excl"]))]
    return {"status": status(prediction), "dirty": dirty,
            "effective": [entry(d) for d in prediction["effective"]],
            "management": [entry(d) for d in prediction["management"]],
            "artifacts": [[a[k] for k in ("g", "a", "ver", "ext", "cls", "scope", "trail")]
                          for a in prediction["artifacts"]],
            **{k: prediction[k] for k in KINDS}}


def differences(model, actual, fields=("effective", "management", "dirty", "artifacts", *KINDS)):
    if model["status"] != actual["status"]:
        return [f"status: model {model['status']}, Maven {actual['status']} {actual.get('message', '')}"]
    if model["status"] != "ok":
        return []
    return [f"{f}: model {model[f]}, Maven {actual[f]}"
            for f in fields if model[f] != actual[f]]


def expectation(fixture, version, mode):
    """'expected', or the last override whose words all describe the session."""
    expected = fixture["expected"]
    for words, value in fixture.get("overrides", {}).items():
        if set(words.split()) <= {version, mode, mode[:2]}:
            expected = value
    if isinstance(expected, str):
        return {"status": expected}
    return {"status": "ok", **{k: [n if re.search(r"\.[a-z]+$", n) else n + ".jar" for n in expected[k].split()]
                               for k in KINDS}}


def unexpected(fixtures, predictions):
    """Differences between the model and the hand-derived expectations."""
    problems = []
    for fixture, prediction in zip(fixtures, predictions):
        if "expected" not in fixture:
            continue
        for version, mode, timing in SESSIONS:
            wanted, model = expectation(fixture, version, mode), prediction[version, mode, timing]
            model = {**model, "status": status(model)}
            wrong = [k for k in wanted if model[k] != wanted[k]]
            if wrong:
                problems.append(f"{fixture['name']} {version} {mode} {timing}: " + "; ".join(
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
    options.add_argument("--kind", choices=("plain", "rich", "layered", "raw"), default="plain")
    options.add_argument("--seed", type=int, default=1)
    options.add_argument("--keep", type=Path, help="existing directory for workspaces and logs")
    args = options.parse_args()
    if args.generated:
        fixtures = [dict(w, name=f"{args.kind}-{args.seed}-{n}") for n, w in
                    enumerate(generate.worlds(args.generated, args.seed, args.kind))]
        if args.only:
            fixtures = [f for f in fixtures if f["name"] in args.only.split(",")]
    else:
        fixtures = load(args.only)
    worlds = [world(f) for f in fixtures]
    problems, timeouts, timing, compared = [], [], [], 0
    with tempfile.TemporaryDirectory() as scratch:
        work = args.keep.resolve() if args.keep else Path(scratch)
        predictions = predict(worlds, "tlc", work)
        # everystate is slower than TLC on this kind of evaluation.
        shared = worlds[:100] if args.generated else worlds
        if predict(shared, "everystate", work) != predictions[:len(shared)]:
            problems.append("TLC and everystate predict different results")
        print(f"{len(worlds)} worlds predicted by TLC, {len(shared)} of them also by everystate")
        certified = [p["certificate"] for p in predictions]
        print(f"Reference: {certified.count('certified')} certified, {certified.count('refuted')} refuted,"
              f" {certified.count('not covered')} not covered")
        problems += [f"{f['name']}: refuted by Certificate.tla" for f, c in zip(fixtures, certified) if c == "refuted"]
        if not args.generated:
            problems += unexpected(fixtures, predictions)
            print(f"{sum('expected' in f for f in fixtures)} hand-derived expectations checked against the model")
            for fixture in fixtures:
                if "model-error" in [fixture.get("expected"), *fixture.get("overrides", {}).values()]:
                    problems.append(f"{fixture['name']}: the expected model-error states no cause")
        for version, (home, _, modes) in {} if args.model_only else VERSIONS.items():
            crash = {n for n, p in enumerate(predictions) for m in modes for t in TIMINGS
                     if p[version, m, t]["status"] in ("endless", "model-error")}
            alone = crash | {n for n, w in enumerate(worlds) if w["modules"]}
            base = workspace(worlds, home, work, alone)
            for mode in list(modes)[:None if args.modes == "all" else 1]:
                actual = observe(base, home, mode, worlds, alone)
                bad = 0
                for fixture, prediction, seen in zip(fixtures, predictions, actual):
                    label = f"{fixture['name']} {version} {mode}"
                    if seen["status"] == "timeout":
                        timeouts.append(label)
                        continue
                    compared += 1
                    allowed = [normalize(prediction[version, mode, t]) for t in TIMINGS]
                    found = differences(allowed[0], seen)
                    if any(a != allowed[0] for a in allowed):
                        # Maven gives one of several results, depending on timing. The
                        # collected graph can mix them, so only the results count.
                        timing.append(label)
                        if any(not differences(a, seen, ("artifacts", *KINDS)) for a in allowed):
                            found = []
                    if "expected" in fixture and seen["status"] == "ok":
                        wanted = expectation(fixture, version, mode)
                        found += [f"{k}: expected {wanted[k]}, Maven {seen[k]}"
                                  for k in KINDS if k in wanted and wanted[k] != seen[k]]
                    bad += bool(found)
                    problems += [f"{label}: {f}" for f in found]
                print(f"Maven {version} {mode}: {len(worlds)} worlds, {bad} differ")
    print(f"Compared {compared}, timing-dependent {len(timing)}, timeouts {len(timeouts)},"
          f" mismatches {len(problems)}")
    # Maven gave one of the results that the model allows for these.
    for line in timing:
        print("TIMING", line)
    for line in timeouts:
        print("TIMEOUT", line)
    for line in problems:
        print("MISMATCH", line)
    sys.exit(bool(problems or timeouts))


if __name__ == "__main__":
    main()
