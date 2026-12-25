"""Fetch the POMs that a real project needs, and translate them into a world.

Only POM bytes and maven-metadata.xml are read. No Maven or Resolver class
takes part, so that an error of theirs cannot hide in the input. The model
says what a world lacks (lookups in checks/Predict.tla). That is fetched, and
the model asked again, until everything it names is there or is known not to
exist. A project that cannot be translated is excluded with one of REASONS.
"""
import hashlib
from html.entities import name2codepoint
import json
from pathlib import Path
import re
import time
import urllib.error
import urllib.request
from xml.etree import ElementTree as ET

import corpus
import versions

# Listed by the metadata of Central that Maven's guide to mirrors refers to.
SOURCE = "https://maven-central.storage-download.googleapis.com/maven2/"
CENTRAL = re.compile(r"https?://(repo1?\.maven(\.apache)?\.org|central\.maven\.org)/(maven2|eclipse)?/?$")
PAUSE, MOST = 1.0, 15000

# Why a project is not compared. The list is closed.
REASONS = {
    "unreadable": "a POM is not well-formed XML",
    "model-version": "a POM has another model version than 4.0.0",
    "environment-profile": "a profile that depends on the JDK, the system, a file or an environment variable matters",
    "expression": "an expression in a relevant place has a value that the model does not know",
    "system-path": "a system path is not literal",
    "snapshot": "a version is a snapshot",
    "repository": "a POM adds a repository for releases that is not Central",
    "parent-range": "a parent or an import has a version range or expression",
    "extension": "reading the POM needs a build extension or a packaging that is not in EXTENSIONS of checks/real.py",
    "version": "a version is outside the bounds of Versions.tla, and a range needs its order",
}


class Excluded(Exception):
    def __init__(self, reason, detail):
        super().__init__(f"{reason}: {detail}")
        self.reason, self.detail = reason, detail
        assert reason in REASONS


class Blocked(Exception):
    """The source asked for less, or the budget is used up."""


class Store:
    """A cache that never fetches twice. missing.json holds the paths that
    the source does not have."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.ledger = self.folder / "missing.json"
        self.missing = json.loads(self.ledger.read_text()) if self.ledger.exists() else {}
        self.count = self.folder / "requests"
        self.block = self.folder / "blocked"
        self.last = 0.0

    def get(self, path):
        """The bytes, or None if the source has no such file."""
        file = self.folder / "files" / path
        if not file.resolve().is_relative_to((self.folder / "files").resolve()):
            raise RuntimeError(f"{path} leaves the cache")
        if file.exists():
            return file.read_bytes()
        if path in self.missing:
            return None
        if not re.fullmatch(r"[A-Za-z0-9_.+~/-]+", path):
            # No repository path. Maven would ask in vain.
            self.lacks(path, "not a path")
            return None
        if self.block.exists() and time.time() - self.block.stat().st_mtime < 3600:
            raise Blocked("less than an hour since the last 429")
        done = int(self.count.read_text()) if self.count.exists() else 0
        if done >= MOST:
            raise Blocked(f"{done} requests")
        time.sleep(max(0.0, self.last + PAUSE - time.monotonic()))
        self.count.write_text(str(done + 1))
        request = urllib.request.Request(SOURCE + path, headers={"User-Agent": "python-urllib"})
        try:
            with urllib.request.urlopen(request, timeout=60) as answer:
                content, stated = answer.read(), answer.headers.get("x-goog-meta-checksum-sha1")
        except urllib.error.HTTPError as e:
            if e.code == 429:
                self.block.touch()
                raise Blocked("429") from e
            if e.code != 404:
                raise
            self.lacks(path, "404")
            return None
        finally:
            self.last = time.monotonic()
        if stated and stated != hashlib.sha1(content).hexdigest():
            raise RuntimeError(f"{path} does not have the stated checksum")
        file.parent.mkdir(parents=True, exist_ok=True)
        part = file.with_name(file.name + ".part")
        part.write_bytes(content)
        part.replace(file)
        return content

    def lacks(self, path, why):
        self.missing[path] = why
        self.ledger.write_text(json.dumps(self.missing, indent=1, sort_keys=True))


def pom_path(key):
    group, name, version = key.split(":")
    return f"{group.replace('.', '/')}/{name}/{version}/{name}-{version}.pom"


def metadata_path(ga):
    group, name = ga.split(":")
    return f"{group.replace('.', '/')}/{name}/maven-metadata.xml"


# -- one POM --------------------------------------------------------------------

def tree(content, name):
    """The elements without namespaces. MavenXpp3Reader knows the entities of
    HTML, an XML parser does not."""
    known = lambda m: m[0] if m[1].decode() in ("amp", "lt", "gt", "quot", "apos") or m[1].decode() not in name2codepoint \
        else b"&#%d;" % name2codepoint[m[1].decode()]
    try:
        root = ET.fromstring(re.sub(rb"&([A-Za-z]+[0-9]*);", known, content))
    except ET.ParseError as e:
        raise Excluded("unreadable", f"{name}: {e}") from e
    for node in root.iter():
        if isinstance(node.tag, str):
            node.tag = node.tag.rpartition("}")[2]
    return root


def text(node, tag):
    return (node.findtext(tag) or "").strip()


def row(node, name):
    """One dependency, as corpus.dependency gives it."""
    optional, path, scope = text(node, "optional"), text(node, "systemPath"), text(node, "scope")
    excluded = [{"g": text(x, "groupId"), "a": text(x, "artifactId")} for x in node.findall("exclusions/exclusion")]
    if "${" in optional or any("${" in v or not v for x in excluded for v in x.values()):
        raise Excluded("expression", f"{name}: optional or exclusion of {text(node, 'artifactId')}")
    if "${" in path or scope == "system" and not path:
        raise Excluded("system-path", f"{name}: {text(node, 'artifactId')} {path}")
    return {"g": text(node, "groupId"), "a": text(node, "artifactId"), "type": text(node, "type"),
            "cls": text(node, "classifier"), "ver": text(node, "version"), "scope": scope,
            "optional": optional.lower() == "true", "excl": excluded, "path": path}


def part(node, name):
    """What a project and a profile have in common."""
    return {"props": {x.tag: (x.text or "").strip() for x in node.findall("properties/*") if isinstance(x.tag, str)},
            "deps": [row(x, name) for x in node.findall("dependencies/dependency")],
            "managed": [row(x, name) for x in node.findall("dependencyManagement/dependencies/dependency")]}


# Names of system properties and of what Maven adds. As a condition or value they depend on the machine.
# checks/test_real.py compares this with the names that Java and the start script of Maven set.
MACHINE = re.compile(r"!?((env|java|javax|jdk|jre|os|user|sun|com\.sun|file|path|line|awt|native|https?|ftp|gopher|socks|networkaddress|"
                     r"std(in|out|err)|library|classworlds|securerandom|maven|settings|session)\..*|(http|https|ftp|socks)(NonP|P)roxy\w*|"
                     r"basedir|baseUri)")
# What a profile that depends on the machine may have. None of it reaches the dependencies, except for properties, which
# are checked by name. Anything else excludes the project.
HARMLESS = {"id", "activation", "properties", "build", "reporting", "modules", "pluginRepositories"}


def profile(node, name):
    """A profile that the world can hold, None for one without activation, or
    the properties of one that depends on the machine."""
    test = node.find("activation")
    if test is None:
        return None
    known = {x.tag for x in test if len(x) or (x.text or "").strip()}
    wanted = text(test, "property/name")
    if known - {"activeByDefault", "property"} or MACHINE.fullmatch(wanted):
        other = {x.tag for x in node if isinstance(x.tag, str)} - HARMLESS
        if other:
            raise Excluded("environment-profile", f"{name}: {text(node, 'id')} has {', '.join(sorted(other))}")
        return {x.tag for x in node.findall("properties/*") if isinstance(x.tag, str)}
    return {"id": text(node, "id") or "default", "default": text(test, "activeByDefault") == "true",
            "property": [{"name": wanted, "value": text(test, "property/value")}] if wanted else [], **part(node, name)}


def foreign(node, name):
    """Repositories that Maven would ask for releases."""
    for item in node.findall("repositories/repository"):
        if text(item, "releases/enabled") != "false" and not CENTRAL.match(text(item, "url").rstrip("/") + "/"):
            raise Excluded("repository", f"{name}: {text(item, 'url')}")


def snapshots(node):
    """Repositories for snapshots alone. They count only for ranges."""
    return [text(item, "url") for item in node.findall("repositories/repository") if text(item, "releases/enabled") == "false"]


def raw(content, name):
    """The declarations of a POM as corpus.raw_pom gives them, and what was
    left out: urls of repositories for snapshots, and per profile that depends
    on the machine a message and the properties whose values it decides."""
    root = tree(content, name)
    if text(root, "modelVersion") not in ("", "4.0.0"):
        raise Excluded("model-version", f"{name}: {text(root, 'modelVersion')}")
    foreign(root, name)
    profiles, silent, quiet = [], [], snapshots(root)
    for node in root.findall("profiles/profile"):
        found = profile(node, name)
        if isinstance(found, set):
            silent.append((f"{name}: {text(node, 'id')}", found))
        elif found:
            profiles.append(found)
            # Without -D a property switches a profile on only if it must be absent or different.
            if found["default"] or any("!" in (t["name"][:1], t["value"][:1]) for t in found["property"]):
                foreign(node, name)
                quiet += snapshots(node)
    # An active profile of any kind switches off those that are active by default.
    if silent and any(p["default"] and (p["deps"] or p["managed"]) for p in profiles):
        raise Excluded("environment-profile", f"{silent[0][0]} switches off a default profile")
    silent = [(where, names.union(*(p["props"] for p in profiles if p["default"]))) for where, names in silent]
    place = lambda node: [] if node is None else [{"g": text(node, "groupId"), "a": text(node, "artifactId"), "ver": text(node, "version")}]
    parent = place(root.find("parent"))
    if any("${" in v or v[:1] in ("[", "(") or not v for p in parent for v in p.values()):
        raise Excluded("parent-range", f"{name}: parent {parent}")
    return {"g": text(root, "groupId"), "a": text(root, "artifactId"), "ver": text(root, "version"), "parent": parent,
            **part(root, name), "moved": place(root.find("distributionManagement/relocation")), "profiles": profiles}, {"snapshots": quiet, "machine": silent}


# -- one world ------------------------------------------------------------------

EXPRESSION = re.compile(r"\$\{([^}]*)\}")
# What Value in Effective.tla knows, and what Maven knows beyond that.
KNOWN = {"version", "groupId", "artifactId", "parent.version"}
MORE = re.compile(r"(project|pom)\..*|parent\..*|name|description|url|packaging|inceptionYear|modelVersion|(build|scm|organization|"
                  r"distributionManagement|issueManagement|ciManagement|reporting)\..*")


def fields(pom):
    """The strings of a POM that the model expands, with a name for messages."""
    for piece in [pom, *pom["profiles"]]:
        for d in piece["deps"] + piece["managed"]:
            yield from ((d[k], f"{d['g']}:{d['a']}") for k in ("g", "a", "ver", "type", "cls", "scope"))
    yield from ((t[k], "relocation") for t in pom["moved"] for k in t)
    yield from ((pom[k], "own coordinates") for k in ("g", "ver"))


def used(poms):
    """The names of the properties that these strings need, and a place."""
    values = {}
    for pom in poms:
        for piece in [pom, *pom["profiles"]]:
            for k, v in piece["props"].items():
                values.setdefault(k, set()).add(v)
    need, queue = {}, [(s, f"{p['a']}: {place}") for p in poms for s, place in fields(p)]
    while queue:
        string, place = queue.pop()
        for name in EXPRESSION.findall(string):
            if name not in need:
                need[name] = place
                queue += [(v, place) for v in values.get(name, ())]
    return need, values


def known_values(pom, poms):
    """Refuse an expression whose value the model does not know. Maven looks
    in the POM and its parents first, and then asks the machine. So a name
    like that of a system property must be defined there, outside of profiles,
    because those can be inactive."""
    line = [pom]
    while line[-1]["parent"]:
        above = poms.get(":".join(line[-1]["parent"][0][k] for k in ("g", "a", "ver")))
        if above is None or above in line:
            break
        line.append(above)
    own, others = {}, {}
    for p in line:
        for k, v in p["props"].items():
            own.setdefault(k, v)
        for q in p["profiles"]:
            for k, v in q["props"].items():
                others.setdefault(k, []).append(v)
    seen, queue = set(), [(s, f"{p['a']}: {place}") for p in line for s, place in fields(p)]
    while queue:
        string, place = queue.pop()
        for name in set(EXPRESSION.findall(string)) - seen:
            seen.add(name)
            if re.sub(r"^(project|pom)\.", "", name) in KNOWN:
                continue
            if MORE.fullmatch(name) or name not in own and MACHINE.fullmatch(name):
                raise Excluded("expression", f"{pom['a']}: {place} ${{{name}}}")
            queue += [(v, place) for v in [*([own[name]] if name in own else []), *others.get(name, [])]]


def world(root, poms, metadata, machine=()):
    """The input of the model. root and poms hold the results of raw, poms by
    id, metadata the listed versions by group:artifact."""
    every = [root, *poms.values()]
    need, values = used(every)
    for where, names in machine:
        if names & need.keys():
            raise Excluded("environment-profile", f"{where} decides {', '.join(sorted(names & need.keys()))}")
    for pom in every:
        known_values(pom, poms)
    for pom in every:
        for d in [d for piece in [pom, *pom["profiles"]] for d in piece["deps"] + piece["managed"]]:
            if d["type"] == "pom" and d["scope"] == "import" and d["ver"][:1] in ("[", "("):
                raise Excluded("parent-range", f"{pom['a']}: import of {d['a']}")
    known = [s for p in every for s, _ in fields(p)] + [v for n in need for v in values.get(n, ())]
    known = {s for s in known if s and "${" not in s}
    ranges = {s: versions.constraint(s) for s in known if s[:1] in ("[", "(")}
    for s in known:
        if s.endswith("-SNAPSHOT"):
            raise Excluded("snapshot", s)
    items, lost = {}, []
    wanted = {k.split(":")[2] for k in poms} | {d["ver"] for p in every for piece in [p, *p["profiles"]] for d in piece["deps"] + piece["managed"]}
    wanted |= {v for n in need for v in values.get(n, ())} | {v for known in metadata.values() for v in known}
    wanted |= {r["text"] for c in ranges.values() for r in c}
    for s in {s for s in wanted if s and "${" not in s} - set(ranges):
        try:
            items[s] = versions.items(s)
        except ValueError:
            lost.append(s)
    if ranges and lost:
        raise Excluded("version", ", ".join(sorted(lost)[:3]))
    return {"app": root, "poms": poms, "modules": {}, "order": [], "files": sorted({d["path"] for p in every for d in p["deps"] if d["path"]}),
            "user": {}, "on": [], "off": [], "available": metadata, "ranges": ranges, "items": items}


def listed(content, name):
    return [(x.text or "").strip() for x in tree(content, name).findall("versioning/versions/version")]


def closure(project, store, ask, note=lambda text: None):
    """Fetch until the model names nothing that the source has. ask maps a
    world to its lookups. Returns the world and its lock: the digest of every
    file, and the names that the source does not have."""
    first = store.get(pom_path(project))
    if first is None:
        raise RuntimeError(f"{project} does not exist")
    root, left = raw(first, project)
    quiet, machine = left["snapshots"], left["machine"]
    poms, metadata, absent, digests, step = {}, {}, set(), {}, 0
    queue, ranged = [":".join(p[k] for k in ("g", "a", "ver")) for p in root["parent"]], []
    while True:
        while queue:
            key = queue.pop()
            if key in poms or key in absent:
                continue
            content = store.get(pom_path(key))
            if content is None:
                absent.add(key)
                continue
            digests[key] = content
            poms[key], more = raw(content, key)
            quiet += more["snapshots"]
            machine += more["machine"]
            # The model names every parent of a POM. Following them here saves runs.
            queue += [":".join(p[k] for k in ("g", "a", "ver")) for p in poms[key]["parent"]]
        for ga in ranged:
            content = store.get(metadata_path(ga))
            metadata[ga] = [] if content is None else listed(content, ga)
            if content is None:
                absent.add(ga)
            else:
                digests[ga] = content
        item = world(root, poms, metadata, machine)
        if item["ranges"] and quiet:
            raise Excluded("repository", f"a range and the snapshots of {quiet[0]}")
        step += 1
        lacks = ask(item)
        queue = [k for k in lacks["poms"] if k not in absent]
        ranged = sorted({":".join(k.split(":")[:2]) for k in lacks["metadata"]} - metadata.keys())
        note(f"step {step}: {len(poms)} POMs, {len(queue)} more, {len(ranged)} metadata")
        if not queue and not ranged:
            return item, {"project": project, "source": SOURCE, "steps": step, "root": hashlib.sha256(first).hexdigest(),
                          "files": {key: hashlib.sha256(content).hexdigest() for key, content in sorted(digests.items())},
                          "absent": sorted(absent),
                          # Profiles left out although they set properties. No field that the model reads uses these.
                          "unread": sorted(f"{where} sets {', '.join(sorted(names))}" for where, names in machine if names)}


def locked(lock, store):
    """The bytes behind a lock: the root, and the others by id. A POM has
    three parts in its id, metadata has two."""
    def content(path, digest):
        found = store.get(path)
        if found is None or hashlib.sha256(found).hexdigest() != digest:
            raise RuntimeError(f"{path} is not the locked file")
        return found
    return content(pom_path(lock["project"]), lock["root"]), {
        key: content((pom_path if key.count(":") == 2 else metadata_path)(key), digest) for key, digest in lock["files"].items()}


def rebuild(lock, store):
    """The world of a lock, without asking the model."""
    first, files = locked(lock, store)
    root, left = raw(first, lock["project"])
    machine, poms, metadata = left["machine"], {}, {ga: [] for ga in lock["absent"] if ga.count(":") == 1}
    for key, content in files.items():
        if key.count(":") == 1:
            metadata[key] = listed(content, key)
        else:
            poms[key], left = raw(content, key)
            machine = machine + left["machine"]
    return world(root, poms, metadata, machine)
