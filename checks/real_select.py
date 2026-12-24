"""Choose the real projects to compare, before any of them is looked at.

The frame is every managed dependency of the pinned BOM that is not an import.
Groups are ranked by a salted SHA-256, and each group gives the artifact with
the lowest one, in the version that the BOM states. Ranks 1 to 60 are the run
set, the others the hold-out. Nothing is replaced later.

The frame is biased: these are JVM libraries that the Spring Boot team
curates, with maintained POMs. It says nothing about Central as a whole.

Usage: python3 -I checks/real_select.py BOM > real/selection.json
"""
import hashlib
import json
from pathlib import Path
import re
import sys
from xml.etree import ElementTree as ET

BOM = "org.springframework.boot:spring-boot-dependencies:4.2.1"
SALT = "real-1:"
RUN = 60
POM = "{http://maven.apache.org/POM/4.0.0}"


def rank(text):
    return hashlib.sha256((SALT + text).encode()).hexdigest()


def frame(content):
    """The managed versions as group -> artifact -> version. The BOM may use
    its own properties and coordinates. Anything else stops the selection."""
    root = ET.fromstring(content)
    if root.find(f"{POM}parent") is not None:
        raise SystemExit("The BOM has a parent, which this script does not read")
    text = lambda node, tag: (node.findtext(POM + tag) or "").strip()
    known = {node.tag.removeprefix(POM): (node.text or "").strip() for node in root.findall(f"{POM}properties/*")}
    known |= {f"project.{tag}": text(root, tag) for tag in ("groupId", "artifactId", "version")}
    stated = ":".join(text(root, tag) for tag in ("groupId", "artifactId", "version"))
    if stated != BOM:
        raise SystemExit(f"This is {stated}, not {BOM}")

    def expand(value, seen=()):
        def one(match):
            if match[1] in seen or match[1] not in known:
                raise SystemExit(f"Cannot expand {match[0]}")
            return expand(known[match[1]], (*seen, match[1]))
        return re.sub(r"\$\{([^}]*)\}", one, value)

    groups, entries, imports = {}, 0, 0
    for node in root.findall(f"{POM}dependencyManagement/{POM}dependencies/{POM}dependency"):
        if text(node, "scope") == "import":
            imports += 1
            continue
        entries += 1
        group, name, version = (expand(text(node, tag)) for tag in ("groupId", "artifactId", "version"))
        # Entries that differ in type or classifier share one POM.
        if groups.setdefault(group, {}).setdefault(name, version) != version:
            raise SystemExit(f"{group}:{name} has two versions")
    return groups, entries, imports


def select(content):
    groups, entries, imports = frame(content)
    rows = []
    for number, group in enumerate(sorted(groups, key=rank), 1):
        name = min(groups[group], key=lambda a: rank(f"{group}:{a}"))
        rows.append({"rank": number, "set": "run" if number <= RUN else "hold-out",
                     "project": f"{group}:{name}:{groups[group][name]}"})
    return {"bom": BOM, "sha256": hashlib.sha256(content).hexdigest(), "salt": SALT, "entries": entries,
            "imports": imports, "artifacts": sum(map(len, groups.values())), "groups": len(groups), "ranked": rows}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    sys.stdout.write(json.dumps(select(Path(sys.argv[1]).read_bytes()), indent=1) + "\n")
