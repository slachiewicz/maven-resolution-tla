"""Predict classpaths for the corpus and compare them with real Maven.

Each fixture states its POMs and a hand-derived expectation. The model reads
the POMs, never the expectation. Maven reads the same POMs. All three must
agree. Worlds are batched into one reactor per Maven run and are isolated by
groupId, so that they share nothing but the process.

Usage: python3 checks/corpus.py [--modes default|all] [--only NAME] [--model-only]
                                [--generated COUNT] [--seed N] [--kind plain|rich|layered|raw|managed]
"""
import argparse
from collections import Counter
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
# with the skipper that the model uses. The first mode is the default. Every
# mode exists twice, as collector/skipper with the classic dependency manager
# and as collector/skipper/transitive. See maven_can.
def managers(modes):
    return {**modes, **{f"{mode}/transitive": skipper for mode, skipper in modes.items()}}


VERSIONS = {
    "3.9.16": (Path(os.environ.get("MAVEN_3_9", ROOT / "tools/apache-maven-3.9.16")).resolve(), 1,
               managers({"bf/true": "ga", "bf/false": "none", "df/false": "none"})),
    "3.10.3": (Path(os.environ.get("MAVEN_3_10", ROOT / "tools/apache-maven-3.10.3")).resolve(), 2,
               managers({"bf/versioned": "gav", "bf/versionless": "ga", "bf/false": "none", "df/false": "none"})),
}
TIMINGS = ("late", "early", "last")
# DefaultRepositorySystemSessionFactory of maven-core 3.10.3 reads this. 3.9.16
# has no such setting and always uses the classic manager.
TRANSITIVITY = "maven.resolver.dependencyManagerTransitivity"


def manager_of(mode):
    return "transitive" if mode.endswith("/transitive") else "classic"


def maven_can(version, mode):
    return version != "3.9.16" or manager_of(mode) == "classic"


def chosen(version, which):
    """All modes, or the default collector settings with both managers."""
    modes = list(VERSIONS[version][2])
    return modes if which == "all" else [modes[0], f"{modes[0]}/transitive"]


SESSIONS = {(version, mode, timing): {"resolver": resolver, "collector": mode[:2], "skipper": skipper,
                                    "manager": manager_of(mode), "timing": timing, "alone": False}
            for version, (_, resolver, modes) in VERSIONS.items() for mode, skipper in modes.items()
            for timing in TIMINGS}
# The Resolver of 3.9.16 without Maven. Projects leave BOMs in the cache of a
# build, and descriptors get them from there. 3.10.3 keeps the two apart.
ALONE = {("3.9.16 alone", mode, timing): {**session, "alone": True}
         for (version, mode, timing), session in SESSIONS.items() if version == "3.9.16"}


def without_maven(version):
    return "3.9.16 alone" if version == "3.9.16" else version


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
    """The model input: raw POMs and the command line, without expectation.
    A real project comes as such an input, with its coordinates under "real"."""
    if "world" in fixture:
        return fixture["world"]

    def table(key):
        return {":".join(coordinates(k)): raw_pom(v, *coordinates(k)) for k, v in fixture.get(key, {}).items()}

    poms, modules = table("poms"), table("modules")
    app = raw_pom({**fixture.get("app", {}), "deps": fixture["direct"], "managed": fixture.get("managed", [])},
                  GROUP, "app", "1")
    active = fixture.get("activate", [])
    result = {"app": app, "poms": poms, "modules": modules, "order": list(modules), "files": fixture.get("files", []),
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

def evaluate(worlds, engine, work, changed, wanted=("predictions",), limits=(), timeout=None, arguments=()):
    """Run checks/Predict.tla in a folder of its own and return the folder.
    limits are options for the JVM of TLC, arguments those of TLC."""
    folder = Path(tempfile.mkdtemp(prefix="model-", dir=work))
    for source in (ROOT / "Resolver.tla", ROOT / "Versions.tla", ROOT / "Certificate.tla", ROOT / "Effective.tla",
                   HERE / "Lookups.tla", HERE / "Predict.tla"):
        (folder / source.name).write_text((changed or {}).get(source.name, source.read_text()))
    (folder / "Predict.cfg").write_text("INIT Init\nNEXT Next\n")
    (folder / "worlds.json").write_text(json.dumps({"worlds": worlds, "sessions": [*SESSIONS.values(), *ALONE.values()], "wanted": wanted}))
    command = ([EVERYSTATE, "Predict.tla"] if engine == "everystate" else
               ["java", "-Xss64m", "-XX:+UseParallelGC", *limits, "-cp", TLA, "tlc2.TLC", *arguments, "Predict.tla"])
    p = subprocess.run(command, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout)
    if p.returncode or "No error has been found" not in p.stdout:
        raise RuntimeError(f"{engine} failed\n{p.stdout[-6000:]}")
    return folder


def lookups(worlds, work, changed=None, **limits):
    """What each world lacks, as POMs and as ranges without metadata, over all sessions."""
    folder = evaluate(worlds, "tlc", work, changed, ("lookups",), **limits)
    return [{k: sorted(v) for k, v in row.items()} for row in json.loads((folder / "lookups.json").read_text())]


def predict_part(worlds, engine, work, changed, **limits):
    folder = evaluate(worlds, engine, work, changed, **limits)
    predictions = []
    certificates = json.loads((folder / "certificates.json").read_text())
    descriptors = json.loads((folder / "descriptors.json").read_text())
    for item, row, read, certificate in zip(worlds, json.loads((folder / "predictions.json").read_text()), descriptors, certificates):
        results = dict(zip([*SESSIONS, *ALONE], row))
        for version, mode, timing in results:
            own = results[version, mode, timing]
            if own:
                # A world without POMs has no table, but an empty list.
                own["descriptors"] = dict(read[2 if version not in VERSIONS else VERSIONS[version][1] - 1])
            else:
                # Left out by Same in Predict.tla: like Maven, or like "late".
                like_maven = version not in VERSIONS and not item["user"]
                results[version, mode, timing] = results["3.9.16" if like_maven else version, mode,
                                                         timing if like_maven else "late"]
        results["certificate"] = certificate
        predictions.append(results)
    return predictions


def predict(worlds, engine, work, changed=None, **limits):
    """Evaluate the model. `changed' maps a module name to a replacement text."""
    size = max(20, -(-len(worlds) // (os.cpu_count() or 1)))
    parts = [worlds[n:n + size] for n in range(0, len(worlds), size)]
    with ThreadPoolExecutor() as pool:
        return [p for part in pool.map(lambda w: predict_part(w, engine, work, changed, **limits), parts) for p in part]


# -- Maven --------------------------------------------------------------------

def add(parent, tag, text=None):
    node = ET.SubElement(parent, tag)
    if text is not None:
        node.text = str(text)
    return node


def group_id(world_id, group):
    """The groups of a real project, which has no world_id, stay as they are."""
    return group if group == "*" or world_id is None else world_id if group == GROUP else f"{world_id}.{group}"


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
    if raw["g"]:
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
        if "${" not in extension + row["cls"]:
            variants.add((extension, row["cls"] or classifier))
    # Those that a real project states with an expression.
    variants |= set(item.get("variants", ()))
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
    subprocess.run(["javac", "-proc:none", "-nowarn", "-cp", classpath, "-d", classes, HERE / "Observe.java", HERE / "Harness.java"],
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
        module = base / group
        module.mkdir()
        if "real" in item:
            group = None
        parents = publish(repo, group, item, files)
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
            add(modules, "module", module.name)
    (base / "pom.xml").write_bytes(ET.tostring(root))
    return base


# Exceptions that DependencyResolutionException lists, with the artifact.
FAILURES = [
    ("no-version", re.compile(r"(?:\S+Exception: )?No versions available for (.+) within specified range$")),
    ("version-conflict", re.compile(r"(?:.+; )?Could not resolve version conflict among \[(.*)\]$")),
    ("bad-descriptor", re.compile(r"Failed to read artifact descriptor for (\S+)$")),
    ("bad-descriptor", re.compile(r"Artifact descriptor resolution of (\S+) already failed in this session")),
]
# Reasons why one listed dependency was not resolved.
UNRESOLVED = [
    ("missing", re.compile(r"Cannot access central \(\S+\) in offline mode and the artifact \S+ has not been downloaded"
                           # From the server of checks/real.py, the first time and later in the same session.
                           r"|Could not find artifact \S+ in local \(http://127\.0\.0\.1:\d+/\)|\S+ was not found in http://127\.0\.0\.1:\d+/ during")),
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


def invalid(log):
    """The numbers of the worlds with a project that Maven could not build."""
    named = re.findall(r"^\[ERROR\]   The project (\S+) \(.*\) has \d+ errors?$", log, re.M)
    return {int(n) for name in named for n in WORLD.findall(name)}


def model_errors(log, world):
    """The causes for the app of one world and those for its other modules,
    from the summary that ends a build with invalid POMs. Maven reads the model
    of every module, so one invalid POM fails all worlds of a reactor. A cause
    counts only if the project, its file and every artifact in the message
    belong to this world. The second list has pairs of cause and module."""
    causes, siblings, blamed, own = set(), set(), set(), ""
    for line in log.splitlines():
        line = re.sub(r"^\[\w+\] ", "", line)
        if re.match(r"  The project \S+ \(.*\) has \d+ errors?$", line):
            worlds = {int(n) for n in WORLD.findall(line)}
            own = line.split()[2] if worlds == {world} else ""
            if not own:
                blamed.add(line.split()[2])
        elif not line.startswith("    "):
            own = ""
        elif own:
            message = line.strip()
            foreign = {int(n) for n in WORLD.findall(message)} - {world}
            cause = (f"foreign ({message})" if foreign else
                     next((name for name, known in CAUSES if known.match(message)), f"unknown ({message})"))
            if own.startswith(f"w{world}:app:"):
                causes.add(cause)
            else:
                siblings.add((cause, own_name(own, world)))
    if not causes and not siblings:
        causes = {"none of its own, but " + " ".join(sorted(blamed))}
    return causes, siblings


def model_error(causes, siblings):
    """The status names the causes of the app, or else those of the modules.
    siblings are compared on their own too, so none is ignored."""
    names = sorted(causes) or sorted(f"{cause} in {module}" for cause, module in siblings)
    return {"status": "model-error/" + ",".join(names), "siblings": sorted(map(list, siblings))}


def own_name(text, world):
    """Coordinates with the group as the fixture has it. Those of another
    world stay as they are, so that they match nothing."""
    group, colon, rest = text.partition(":")
    owner, _, inner = group.partition(".")
    return (inner or GROUP) + colon + rest if owner == f"w{world}" else text


def failures(lines, world):
    """What went wrong with which artifact, as cause/coordinates."""
    found, waiting, cause = set(), None, False
    for line in lines:
        if line.startswith("\t") and waiting:
            reason = next((name for name, known in UNRESOLVED if known.search(line)), "unknown")
            found.add(f"{reason}/{own_name(waiting, world)}")
            waiting, cause = None, True
            continue
        listed = re.match(r"dependency: (.+) \(\w*\??\)$", line)
        name, match = next(((n, m) for n, known in FAILURES if (m := known.match(line))), (None, None))
        if listed or match:
            cause = False
        if listed:
            waiting = listed[1]
        elif name == "version-conflict":
            # Each path ends in a version constraint, which has no colon.
            found |= {f"{name}/{own_name(path.split(' -> ')[-1].rpartition(':')[0], world)}"
                      for path in re.split(r", (?=w\d+[.:])", match[1])}
        elif match:
            found.add(f"{name}/{own_name(match[1], world)}")
        elif line.startswith("\t"):
            # The cause of the exception above can have several lines.
            cause = True
        elif line.strip() and not cause:
            found.add(f"unknown/{line}")
    return " ".join(sorted(found)) or "unknown failure"


def aliased(log, project):
    """The log of a real project with the names of a world in the messages of
    Maven about the project itself. The observer uses them already."""
    group, name, version = map(re.escape, project.split(":"))
    log = re.sub(rf"(?<=Failed to execute goal on project ){name}(: .*?){group}:{name}:jar:{version}", r"app\1w0:app:jar:1", log)
    log = re.sub(rf"(?<=The project ){group}:{name}:{version}(?= \()", "w0:app:1", log)
    return re.sub(rf"(?<=[\[ ]){group}:{name}:jar:{version}(?= -> )", "w0:app:jar:1", log)


def parse(log, count, project=None):
    """Return one observation per world, keyed like the model's output.
    project has the coordinates if the only world is a real project."""
    seen, current, failed, row = {}, None, None, None
    if project:
        log = aliased(log, project)
    for line in log.splitlines():
        line = re.sub(r"^\[\w+\] ", "", line)
        tag, _, rest = line.partition(" ")
        failure = re.match(r"Failed to execute goal on project app: .*?w(\d+):app:jar:1", line)
        if tag in ("MODEL", "BEGIN", "DESCRIPTORS"):
            group, name = rest.split(":")
            world = int(re.match(r"w(\d+)", group)[1])
            current = {"status": "incomplete", "dirty": [], "artifacts": [], "effective": [], "management": [],
                       "descriptors": {}, **{k: [] for k in KINDS}}
            if name == "app":
                current = seen.setdefault(world, current)
        elif tag in ("MODEL_END", "DESCRIPTORS_END"):
            current = None
        elif tag == "END":
            current["status"] = "ok"
            current = None
        elif failure:
            failed = int(failure[1])
            lines = []
        elif failed is not None:
            # The causes follow on their own lines, up to the help reference.
            if "[Help" in line:
                seen.setdefault(failed, {"effective": [], "management": [], "descriptors": {}})["status"] = failures(lines, failed)
                failed = None
            lines.append(line)
        elif current is None:
            continue
        elif tag == "CP":
            kind, name = rest.split(" ", 1)
            current[kind].append(name)
        elif tag in ("EFFECTIVE", "MANAGEMENT"):
            group, *fields = rest.split("|")
            current[tag.lower()].append([own_name(group, world), *fields])
        elif tag == "DESCRIPTOR":
            name, result, *target = rest.split(" ")
            row = {"status": result, "target": own_name(target[0], world) if target else "", "declared": [], "managed": []}
            current["descriptors"][own_name(name, world)] = row
        elif tag in ("DECLARED", "MANAGED"):
            group, *fields = rest.split("|")
            row[tag.lower()].append([own_name(group, world), *fields])
        elif tag == "SESSION":
            key, value = rest.split(" ", 1)
            current.setdefault("session", {})[key] = value
        elif tag == "ENDLESS":
            current["status"] = "endless"
            current = None
        elif tag == "DIRTY":
            path, scope, loop, fixed, file = rest.split()
            current["dirty"].append([path, scope, loop == "true", fixed == "true", "" if file == "-" else file])
        elif tag == "ARTIFACT":
            group, name, version, extension, classifier, scope, trail = rest.split("|")
            # The model knows only names here. Those of another world stay whole.
            names = [part.split(":")[1] if project or own_name(part, world) != part else part for part in trail.split()[1:]]
            current["artifacts"].append([own_name(group, world), name, version, extension, classifier, scope, names])
    if project:
        # The observer is in the same repository.
        for known in seen.values():
            known["descriptors"].pop("fixture:observe:1", None)
    return [seen.get(n, {"status": "not observed"}) for n in range(count)]


def read(log, count, members, project=None):
    """The observations of one Maven run with these worlds."""
    if project:
        log = aliased(log, project)
    result = dict(enumerate(parse(log, count, project)))
    if len(members) == 1 and "java.lang.StackOverflowError" in log:
        result[members[0]] = {**result[members[0]], "status": "endless"}
    elif "Some problems were encountered while processing the POMs" in log or "ProjectBuildingException" in log:
        result.update({n: model_error(*model_errors(log, n))
                       for n in members if result[n]["status"] == "not observed"})
    return result


def maven(base, home, mode, item, target, goal="tree"):
    collector, skipper = mode.split("/")[:2]
    env = dict(os.environ, MAVEN_OPTS="-Xmx1500m")
    active = item["on"] + ["!" + i for i in item["off"]]
    p = subprocess.run(
        [home / "bin/mvn", "-B", "-o", "-fae", "-s", "settings.xml", "-gs", "settings.xml", *target,
         *[f"-D{k}={v}" for k, v in item["user"].items()], *(["-P" + ",".join(active)] if active else []),
         f"-Dmaven.repo.local={base / 'repo'}",
         f"-Daether.dependencyCollector.impl={collector}",
         f"-Daether.dependencyCollector.bf.skipper={skipper}",
         *(["-Dobserve.as=w0"] if "real" in item else []),
         *([f"-D{TRANSITIVITY}=true"] if manager_of(mode) == "transitive" else []), f"fixture:observe:1:{goal}"],
        cwd=base, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=TIMEOUT)
    with open(base / f"maven-{mode.replace('/', '-')}.log", "a") as log:
        log.write(p.stdout)
    return p.stdout


def withdraw(base, numbers):
    """Take worlds out of the shared reactor. They still run with -f."""
    root = ET.parse(base / "pom.xml")
    modules = root.find("modules")
    for module in list(modules):
        if module.text in {f"w{n}" for n in numbers}:
            modules.remove(module)
    root.write(base / "pom.xml")


def observe(base, home, mode, worlds, alone, declared=None):
    """Run worlds with the same command line in one reactor. A world runs on
    its own if it has a reactor itself, or if it would stop the others. alone
    starts with those that the model expects to. If Maven rejects another one,
    it is withdrawn, added to alone, and the batch runs again. So neither a
    wrong prediction nor a POM that is invalid without its own command line
    hides the results of the other worlds.
    Maven resolves a project before its first goal, so the effective models of
    a world that fails there come from another run without resolution. They do
    not depend on the mode, and declared keeps it between calls."""
    seen = [{"status": "not observed"}] * len(worlds)
    declared = {} if declared is None else declared

    def run(members, goal):
        batches = {}
        for n in members:
            key = n if n in alone else json.dumps([worlds[n]["user"], worlds[n]["on"], worlds[n]["off"]])
            batches.setdefault(key, []).append(n)
        queue = list(batches.values())
        while queue:
            batch = queue.pop(0)
            split = [n for n in batch if n in alone]
            if split and len(batch) > 1:
                # Withdrawn by an earlier batch.
                queue += [[n] for n in split] + [b for b in [[n for n in batch if n not in alone]] if b]
                continue
            single = bool(split)
            target = ["-f", f"w{batch[0]}/pom.xml"] if single else ["-pl", ",".join(f"w{n}" for n in batch)]
            try:
                log = maven(base, home, mode, worlds[batch[0]], target, goal)
                stopped = set() if single else invalid(log) - alone
                if stopped:
                    print(f"Not predicted as invalid, run alone from now on: {' '.join(f'w{n}' for n in sorted(stopped))}")
                    withdraw(base, stopped)
                    alone.update(stopped)
                    queue.append(batch)
                    continue
                result = read(log, len(worlds), batch, worlds[batch[0]].get("real"))
            except subprocess.TimeoutExpired:
                result = {n: {"status": "timeout"} for n in batch}
            for n in batch:
                yield n, result[n]

    for n, observation in run(range(len(worlds)), "tree"):
        seen[n] = observation
    failed = [n for n, o in enumerate(seen) if o["status"] not in ("ok", "timeout") and not o["status"].startswith("model-error")]
    declared.update(run([n for n in failed if n not in declared], "model"))
    for n in failed:
        seen[n] = {**seen[n], **{k: declared[n].get(k, "not observed") for k in ("effective", "management", "descriptors")}}
    return seen


# -- Resolver without Maven -------------------------------------------------------

# No maven-core, connectors, transports or plugins. Offline runs need none.
STANDALONE = re.compile(r"maven-resolver-(api|spi|util|impl|named-locks|provider)-|maven-(artifact|model|model-builder|builder-support|"
                        r"repository-metadata)-\d|plexus-(utils|interpolation)-|org\.eclipse\.sisu\.inject-|guice-|guava-|failureaccess-|"
                        r"aopalliance-|asm-|javax\.inject-|(javax|jakarta)\.annotation-api-|slf4j-api-|gson-")


def harness_can(item, prediction):
    """A standalone Resolver has no reactor, and needs effective inputs."""
    return not item["modules"] and all(p["status"] != "model-error" for k, p in prediction.items() if k != "certificate")


def harness(base, home, version, modes, worlds, predictions):
    """Observations per mode and world of the Resolver alone. It reads the
    descriptors from the repository that Maven used. The dependencies and the
    management of the project are those of the model, which the comparison
    with Maven checks."""
    members = [n for n, p in enumerate(predictions) if harness_can(worlds[n], p)]
    named = lambda n: None if "real" in worlds[n] else f"w{n}"
    row = lambda d, n: {**d, "g": group_id(named(n), d["g"]), "path": d["path"] and str(base / "files" / f"w{n}" / d["path"]),
                        "excl": [{"g": group_id(named(n), x["g"]), "a": x["a"]} for x in d["excl"]]}
    inputs = [{"repository": str(base / "repo"), "mode": mode, "collector": mode.split("/")[0], "skipper": mode.split("/")[1],
               "transitive": manager_of(mode) == "transitive",
               "worlds": [{"number": n, "group": f"w{n}", "project": worlds[n].get("real"), "user": worlds[n]["user"],
                           "direct": [row(d, n) for d in predictions[n][without_maven(version), mode, "late"]["effective"]],
                           "managed": [row(d, n) for d in predictions[n][without_maven(version), mode, "late"]["management"]]}
                          for n in members]} for mode in modes]
    (base / "harness.json").write_text(json.dumps(inputs))
    jars = [j for j in (home / "lib").glob("*.jar") if STANDALONE.match(j.name)]
    p = subprocess.run(["java", "-Xmx1500m", "-cp", os.pathsep.join(map(str, [base / "classes", *jars])), "fixture.Harness",
                        base / "harness.json"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                       timeout=TIMEOUT)
    (base / "harness.log").write_text(p.stdout + p.stderr)
    if p.returncode:
        raise RuntimeError(f"The harness failed for {version}\n{p.stderr[-6000:]}")
    parts = re.split(r"^HARNESS (.+)$", p.stdout, flags=re.M)[1:]
    logs = dict(zip(parts[::2], parts[1::2]))
    result = {}
    for mode in modes:
        for n, seen in enumerate(parse(logs[mode], len(worlds), worlds[0].get("real"))):
            if n in members:
                given = normalize(predictions[n][without_maven(version), mode, "late"])
                result[mode, n] = {**seen, "effective": given["effective"], "management": given["management"]}
    return result


# Where two runs of a world part, in the order in which Maven works.
STAGES = (("effective inputs", ("effective", "management", "descriptors")), ("session configuration", ("session",)),
          ("collection", ("dirty",)), ("transformation", ("status", "artifacts", *KINDS)))


def stage(one, other, fields=None):
    """The first stage in which two observations differ, or "". A failed world
    has only its inputs and the status."""
    known = [f for _, part in STAGES for f in part]
    if "ok" not in (one["status"], other["status"]) or one["status"] != other["status"]:
        known = ["effective", "management", "descriptors", "status"]
    for name, part in STAGES:
        if any(f in known and (fields is None or f in fields) and one.get(f) != other.get(f) for f in part):
            return name
    return ""


def differing(one, other):
    """The fields that differ, for a message."""
    parts = []
    for field in [f for _, part in STAGES for f in part]:
        a, b = one.get(field), other.get(field)
        if a != b:
            if isinstance(a, dict) and isinstance(b, dict):
                a, b = ({k: v for k, v in x.items() if a.get(k) != b.get(k)} for x in (a, b))
            parts.append(f"{field} {a} and {b}")
    return parts


# Modes with the same collector and the same skipper in both versions.
MATCHED = (("bf/true", "bf/versionless"), ("bf/false", "bf/false"), ("df/false", "df/false"))
RESULT = ("status", "artifacts", *KINDS)


def attribute(seen, count):
    """Explain why the results of two sessions differ, for the default
    collector settings. seen maps version, mode and world to an observation of
    the harness. Between versions, a difference that vanishes when collector
    and skipper are the same comes from the session configuration. Otherwise
    the first stage that differs in a matched pair counts. Between managers the
    session configuration is the cause, and the stage says where it shows."""
    old, new = "3.9.16", "3.10.3"
    rows = []
    same = lambda a, b: all(a.get(f) == b.get(f) for f in RESULT)
    for n in range(count):
        for suffix in ("", "/transitive"):
            pairs = [(seen.get((old, a + suffix, n)), seen.get((new, b + suffix, n))) for a, b in MATCHED]
            one, other = seen.get((old, "bf/true" + suffix, n)), seen.get((new, "bf/versioned" + suffix, n))
            if one and other and not same(one, other):
                inner = [stage(a, b, ("effective", "management", "descriptors", "dirty", *RESULT)) for a, b in pairs if not same(a, b)]
                known = [name for name, _ in STAGES if name in inner]
                rows.append((n, f"versions, {'transitive' if suffix else 'classic'}",
                             stage(one, other, ("effective", "management", "descriptors")) or (known[0] if known else "session configuration")))
        for version, mode in ((old, "bf/true"), (new, "bf/versioned")):
            one, other = seen.get((version, mode, n)), seen.get((version, mode + "/transitive", n))
            if one and other and not same(one, other):
                rows.append((n, f"managers, {version}", "session configuration, shows in " + (
                    stage(one, other, ("dirty", *RESULT)))))
    return rows


# -- comparison -----------------------------------------------------------------

def status(prediction):
    """A failure includes its causes, like model-error/duplicate,parent,
    model-error/invalid in g:s:1 or missing/g:x:jar:1 unresolved/g:y:jar:2."""
    if prediction["status"] == "model-error":
        return model_error(prediction["errors"], prediction["siblings"])["status"]
    return " ".join(sorted("/".join(cause) for cause in prediction["causes"])) or prediction["status"]


def normalize(prediction):
    """Bring a model record into the shape of an observation."""
    dirty = [[">".join(row["path"]), row["scope"], row["loop"], row["fixed"], Path(row["file"]).name] for row in prediction["dirty"]]
    entry = lambda d: [d["g"], d["a"], d["type"] or "jar", d["cls"], d["ver"], d["scope"], Path(d["path"]).name,
                       ",".join(sorted(f"{x['g']}:{x['a']}" for x in d["excl"])), str(d["optional"]).lower()]
    return {"status": status(prediction), "siblings": sorted(prediction["siblings"]), "dirty": dirty,
            "effective": [entry(d) for d in prediction["effective"]],
            "management": [entry(d) for d in prediction["management"]],
            "descriptors": {name: {"status": d["status"], "target": d["target"], "declared": [entry(x) for x in d["deps"]],
                                   "managed": [entry(x) for x in d["managed"]]}
                            for name, d in prediction["descriptors"].items()},
            "artifacts": [[a[k] for k in ("g", "a", "ver", "ext", "cls", "scope", "trail")]
                          for a in prediction["artifacts"]],
            **{k: prediction[k] for k in KINDS}}


def differences(model, actual, fields=("effective", "management", "descriptors", "dirty", "artifacts", *KINDS)):
    if model["status"] != actual["status"]:
        return [f"status: model {model['status']}, Maven {actual['status']}"]
    if model["status"].startswith("model-error"):
        fields = ("siblings",)
    elif model["status"] != "ok":
        fields = [f for f in fields if f in ("effective", "management", "descriptors")]
    found = [f"{f}: model {model[f]}, Maven {actual[f]}"
             for f in fields if f != "descriptors" and model[f] != actual[f]]
    if "descriptors" in fields:
        read = actual["descriptors"] if isinstance(actual["descriptors"], dict) else {}
        found += [f"descriptor {name}: model {model['descriptors'].get(name)}, Maven {read.get(name)}"
                  for name in sorted({*model["descriptors"], *read}) if model["descriptors"].get(name) != read.get(name)]
    return found


def judge(allowed, seen):
    """Compare a world with the results that the model allows. Returns the
    differences, and separately whether only the collected graph is unknown.
    With several results Maven gives one of them, depending on timing. The
    effective model never depends on it. The graph comes from a second
    collection and can mix the results, so it alone is no difference."""
    strict = ("effective", "management", "descriptors", "artifacts", *KINDS)
    if all(a == allowed[0] for a in allowed) or all(differences(a, seen, strict) for a in allowed):
        return differences(allowed[0], seen), False
    return [], seen["status"] == "ok" and all(a.get("dirty") != seen["dirty"] for a in allowed)


def expectation(fixture, version, mode):
    """'expected', or the last override whose words all describe the session.
    None if the fixture says nothing about it: 'expected' is for the classic
    manager, 'transitive' for the other one, where "same" means both."""
    manager = manager_of(mode)
    if "expected" not in fixture or manager not in ("classic", *fixture):
        return None
    expected = fixture["expected"]
    if manager == "transitive" and fixture["transitive"] != "same":
        expected = fixture["transitive"]
    for words, value in fixture.get("overrides", {}).items():
        if set(words.split()) <= {version, mode.removesuffix("/transitive"), mode[:2], manager}:
            expected = value
    if isinstance(expected, str):
        return {"status": expected}
    return {"status": "ok", **{k: [n if re.search(r"\.[a-z]+$", n) else n + ".jar" for n in expected[k].split()]
                               for k in KINDS}}


def unexpected(fixtures, predictions):
    """Differences between the model and the hand-derived expectations."""
    problems = []
    for fixture, prediction in zip(fixtures, predictions):
        for version, mode, timing in SESSIONS:
            wanted, model = expectation(fixture, version, mode), prediction[version, mode, timing]
            if wanted is None:
                continue
            model = {**model, "status": status(model)}
            wrong = [k for k in wanted if model[k] != wanted[k]]
            if wrong:
                problems.append(f"{fixture['name']} {version} {mode} {timing}: " + "; ".join(
                    f"{k} expected {wanted[k]}, model {model[k]}" for k in wrong))
    return problems


def contradicted(wanted, seen, session):
    """Differences between the hand-derived expectation and an observation.
    Empty without an expectation or a readable observation."""
    if wanted is None or seen["status"] == "timeout" or cannot_tell(seen):
        return []
    fields = ["status"] if wanted["status"] != seen["status"] else [k for k in wanted if wanted[k] != seen[k]]
    return [f"{session}: {k} expected {wanted[k]}, observed {seen[k]}" for k in fields]


def load(only=None):
    fixtures = []
    for path in sorted((ROOT / "corpus").glob("*.json")):
        fixtures += [dict(f, file=path.name) for f in json.loads(path.read_text())]
    names = [f["name"] for f in fixtures]
    if len(set(names)) != len(names):
        raise SystemExit("Fixture names are not unique")
    return select(fixtures, only)


def select(fixtures, only):
    """The worlds with these names. Every name must exist."""
    names = {f["name"] for f in fixtures}
    wanted = set(only.split(",")) if only else names
    if wanted - names:
        raise SystemExit(f"Unknown world: {', '.join(sorted(wanted - names))}")
    if not wanted:
        raise SystemExit("No world selected")
    return [f for f in fixtures if f["name"] in wanted]


def shortfall(compared, requested):
    """A run that accounts for less than requested must not pass."""
    return [] if compared == requested else [f"{compared} of {requested} requested results"]


# What became of one case, a world in one session. Every requested case has
# exactly one outcome. The first three were compared.
OUTCOMES = ("agreed", "timing", "mismatched", "unknown", "excluded", "timed-out")
COMPARED = OUTCOMES[:3]
NO_SETTING = "3.9.16 has no setting for the transitive manager"
# everystate is slower than TLC on this kind of evaluation, and far too slow
# for large graphs. The transitive manager of 1.9.27 has its depth in equals,
# so without a skipper it hardly shares lists. Of a generated run it gets the
# worlds with numbers below NUMBERS.
GRAPH, NUMBERS = 100, 120


def sessions(modes):
    """The names of all sessions of a run. They do not depend on the worlds."""
    return ["everystate", "certificate", "expectation",
            *[f"{source} {version} {mode}" for version in VERSIONS for source in ("maven", "harness")
              for mode in chosen(version, modes)]]


def cannot_tell(observation):
    """Maven or the harness gave no result, or one that this program cannot
    read. That is no evidence for or against the model."""
    text = observation["status"]
    return text in ("not observed", "incomplete") or bool(
        re.match(r"unknown( failure$|/)", text) or re.search(r" unknown/|[/,]unknown \(|/none of its own, but", text))


class Outcomes:
    """The outcome of every case, with a reason or the differences."""

    def __init__(self, names):
        self.names, self.cases = names, {}
        # For the report on real projects: what Maven said, and the size of the graph.
        self.facts = {"status": {}, "graph": {}}

    def add(self, session, number, outcome, *notes):
        known = self.cases.setdefault(session, {})
        if outcome not in OUTCOMES or self.names[number] in known:
            raise RuntimeError(f"{self.names[number]} {session}: a second or unknown outcome {outcome}")
        known[self.names[number]] = [outcome, *notes]

    def judge(self, session, number, observation, found, *timing):
        """found has the differences, timing a note if several results are allowed."""
        if observation["status"] == "timeout":
            self.add(session, number, "timed-out")
        elif found and cannot_tell(observation):
            self.add(session, number, "unknown", *found)
        else:
            self.add(session, number, "mismatched" if found else "timing" if timing else "agreed", *(found or timing))

    def count(self, prefix=""):
        return Counter(row[0] for session, rows in self.cases.items() if session.startswith(prefix) for row in rows.values())

    def lines(self):
        """One line per case that did not simply agree. An exclusion is a
        line per reason, since there can be many."""
        left = Counter()
        for session, rows in self.cases.items():
            for name, (outcome, *notes) in rows.items():
                if outcome == "excluded":
                    left[session, notes[0]] += 1
                elif outcome in ("mismatched", "unknown"):
                    yield from (f"{outcome.upper()} {name} {session}: {note}" for note in notes)
                elif outcome != "agreed":
                    yield " ".join([outcome.upper(), name, session, *notes])
        yield from (f"EXCLUDED {number} from {session}: {reason}" for (session, reason), number in left.items())


def summary(count):
    compared = sum(count[o] for o in COMPARED)
    return (f"{sum(count.values())} requested, {compared} compared ({count['agreed']} agreed, {count['timing']} timing-dependent,"
            f" {count['mismatched']} mismatched), {count['unknown']} unknown, {count['excluded']} excluded, {count['timed-out']} timed out")


def check_model(fixtures, worlds, predictions, work, generated, changed, results, limits):
    """Compare the predictions of TLC with everystate and Certificate.tla."""
    size = lambda p: max(len(r["dirty"]) for k, r in p.items() if k != "certificate")
    shared = []
    for n, (fixture, prediction) in enumerate(zip(fixtures, predictions)):
        if generated and int(fixture["name"].rpartition("-")[2]) >= NUMBERS:
            results.add("everystate", n, "excluded", f"number {NUMBERS} or higher")
        elif (generated or "real" in worlds[n]) and size(prediction) > GRAPH:
            results.add("everystate", n, "excluded", "the graph is too large")
        else:
            shared.append(n)
    try:
        others = predict([worlds[n] for n in shared], "everystate", work, changed, **limits) if shared else []
    except subprocess.TimeoutExpired:
        others = []
        for n in shared:
            results.add("everystate", n, "timed-out")
    for n, other in zip(shared, others):
        results.judge("everystate", n, {"status": "ok"}, [] if other == predictions[n] else ["TLC predicts another result"])
    for n, (fixture, prediction) in enumerate(zip(fixtures, predictions)):
        if prediction["certificate"] == "not covered":
            results.add("certificate", n, "excluded", "outside the domain of Certificate.tla")
        else:
            results.judge("certificate", n, {"status": "ok"},
                          [] if prediction["certificate"] == "certified" else ["refuted by Certificate.tla"])


def check_expectations(fixtures, predictions, observed, results):
    """Compare the hand-derived expectations with the predictions of TLC.
    observed has the contradictions with Maven and the harness per fixture."""
    for n, (fixture, prediction) in enumerate(zip(fixtures, predictions)):
        if "expected" not in fixture:
            results.add("expectation", n, "excluded", "no hand-derived expectation")
            continue
        found = [line.removeprefix(fixture["name"] + " ") for line in unexpected([fixture], [prediction])]
        for value in [fixture["expected"], *([fixture["transitive"]] if fixture.get("transitive", "same") != "same" else []),
                      *fixture.get("overrides", {}).values()]:
            if isinstance(value, str) and "/" not in value and value != "endless":
                found.append(f"the expected {value} states no cause or artifact")
            elif isinstance(value, dict) and not {*value["compile"].split(), *value["runtime"].split()} <= {*value["test"].split()}:
                found.append(f"the expected test classpath {value['test']!r} lacks a compile or runtime artifact")
        results.judge("expectation", n, {"status": "ok"}, found + observed[n])


def check(fixtures, modes, work, generated=False, changed=None, model_only=False, only=None, limits=None):
    """Evaluate the model, run Maven and the harness, and compare. Returns the
    outcomes and the observations of the harness. only limits the run to
    one session of Maven or the harness, for checks/minimize.py. limits has
    keyword arguments for evaluate per engine."""
    limits = limits or {}
    worlds, count = [world(f) for f in fixtures], len(fixtures)
    results, standalone = Outcomes([f["name"] for f in fixtures]), {}
    predictions, against = predict(worlds, "tlc", work, changed, **limits.get("tlc", {})), [[] for _ in fixtures]
    if any("real" in w for w in worlds) and count > 1:
        raise ValueError("A real project keeps its groups, so it needs a repository of its own")
    for item, prediction in zip(worlds, predictions):
        if "real" in item:
            results.facts["graph"] = {f"{v} {m}": len(p["dirty"]) for (v, m, t), p in ((k, p) for k, p in prediction.items() if k != "certificate")
                                      if v in VERSIONS and t == "late"}
            item["variants"] = sorted({(a["ext"], a["cls"]) for k, p in prediction.items() if k != "certificate" for a in p["artifacts"]})
    if not only:
        check_model(fixtures, worlds, predictions, work, generated, changed, results, limits.get("everystate", {}))
    wanted_by = lambda source, version: [m for m in chosen(version, modes) if only in (None, f"{source} {version} {m}")]
    for version, (home, _, _) in {} if model_only else VERSIONS.items():
        in_maven, in_harness = wanted_by("maven", version), wanted_by("harness", version)
        if not in_maven and not in_harness:
            continue
        crash = {n for n, p in enumerate(predictions) for m in VERSIONS[version][2] for t in TIMINGS
                 if p[version, m, t]["status"] in ("endless", "model-error")}
        alone = crash | {n for n, w in enumerate(worlds) if w["modules"]}
        base, declared, by_maven = workspace(worlds, home, work, alone), {}, {}
        for mode in in_maven:
            session = f"maven {version} {mode}"
            if not maven_can(version, mode):
                for n in range(count):
                    results.add(session, n, "excluded", NO_SETTING)
                continue
            by_maven[mode] = observe(base, home, mode, worlds, alone, declared)
            if count == 1:
                results.facts["status"][session] = by_maven[mode][0]["status"]
            for n, seen in enumerate(by_maven[mode]):
                if seen["status"] == "timeout":
                    results.judge(session, n, seen, [])
                    continue
                allowed = [normalize(predictions[n][version, mode, t]) for t in TIMINGS]
                found, mixed = judge(allowed, seen)
                against[n] += contradicted(expectation(fixtures[n], version, mode), seen, session)
                results.judge(session, n, seen, found, *["with a graph of no single timing" if mixed else "one of several results"]
                              if any(a != allowed[0] for a in allowed) else [])
        # A hanging harness gives no result for any mode of this version.
        try:
            seen = harness(base, home, version, in_harness, worlds, predictions) if in_harness else {}
        except subprocess.TimeoutExpired:
            seen = None
        standalone.update({(version, mode, n): o for (mode, n), o in (seen or {}).items()})
        for mode in in_harness:
            session = f"harness {version} {mode}"
            for n in range(count):
                if not harness_can(worlds[n], predictions[n]):
                    results.add(session, n, "excluded", "a reactor" if worlds[n]["modules"] else "a model error")
                    continue
                if seen is None:
                    results.add(session, n, "timed-out")
                    continue
                observed = seen[mode, n]
                allowed = [normalize(predictions[n][without_maven(version), mode, t]) for t in TIMINGS]
                found, _ = judge(allowed, observed)
                # The expectation holds for a build, whose cache can matter.
                inside = normalize(predictions[n][version, mode, "late"])
                if not stage(inside, allowed[0]):
                    against[n] += contradicted(expectation(fixtures[n], version, mode), observed, session)
                single = all(a == allowed[0] for a in allowed)
                other = by_maven[mode][n] if mode in by_maven else None
                if single and other and other["status"] != "timeout" and not cannot_tell(other):
                    apart = stage(other, observed)
                    if apart and apart == stage(inside, allowed[0]):
                        print(f"DIFFERENCE {fixtures[n]['name']} {session} and Maven, as predicted: {apart}")
                    elif apart or stage(inside, allowed[0]):
                        found.append(f"Maven and the harness part in {apart}: " + "; ".join(differing(other, observed)))
                results.judge(session, n, observed, found, *[] if single else ["one of several results"])
    if not only:
        check_expectations(fixtures, predictions, against, results)
    return results, standalone


def main():
    options = argparse.ArgumentParser()
    options.add_argument("--modes", choices=("default", "all"), default="all")
    options.add_argument("--only")
    options.add_argument("--model-only", action="store_true")
    options.add_argument("--generated", type=int, default=0)
    options.add_argument("--kind", choices=generate.KINDS, default="plain")
    options.add_argument("--seed", type=int, default=1)
    options.add_argument("--keep", type=Path, help="existing directory for workspaces and logs")
    args = options.parse_args()
    fixtures = select(generate.named(args.generated, args.seed, args.kind) if args.generated else load(), args.only)
    with tempfile.TemporaryDirectory() as scratch:
        work = args.keep.resolve() if args.keep else Path(scratch)
        results, standalone = check(fixtures, args.modes, work, bool(args.generated), model_only=args.model_only)
    sys.exit(report(fixtures, args.modes, results, standalone, model_only=args.model_only))


def report(fixtures, modes, results, standalone, named=None, model_only=False):
    """Print the outcomes. Returns whether one of them is bad."""
    for session, rows in results.cases.items():
        print(f"{session}: {summary(Counter(row[0] for row in rows.values()))}")
    if modes == "all" and not model_only:
        reasons = attribute(standalone, len(fixtures))
        for n, pair, reason in reasons:
            print(f"DIFFERENCE {fixtures[n]['name']} between {pair}: {reason}")
        for (pair, reason), number in sorted(Counter((pair, reason) for _, pair, reason in reasons).items()):
            print(f"Attributed {number} between {pair} to {reason}")
    for line in results.lines():
        print(line)
    missing = [] if model_only else shortfall(sum(results.count().values()), len(fixtures) * len(named or sessions(modes)))
    for line in missing:
        print("LOST", line)
    for source in ("maven", "harness"):
        print(f"{source}: {summary(results.count(source))}")
    count = results.count()
    return bool(missing or count["mismatched"] or count["unknown"] or count["timed-out"])


if __name__ == "__main__":
    main()
