"""Check the exporter and the backstop of the real projects, on made-up POMs.

No network. Every reason for an exclusion has a POM, and a nearby one that is
accepted. The backstop must report a POM that the lock lacks, and a world
that says something else than the original POMs.
"""
import hashlib
from pathlib import Path
import sys
import tempfile

import corpus
import real
import real_export as export


class Files:
    """A source that holds these POMs and metadata."""

    def __init__(self, files):
        self.files = files

    def get(self, path):
        return self.files.get(path)


def pom(key, content="", head=""):
    group, name, version = key.split(":")
    return (f'<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion>{head}<groupId>{group}</groupId>'
            f"<artifactId>{name}</artifactId><version>{version}</version>{content}</project>").encode()


def dep(key, more=""):
    group, name, version = key.split(":")
    return f"<dependency><groupId>{group}</groupId><artifactId>{name}</artifactId><version>{version}</version>{more}</dependency>"


def deps(*rows):
    return f"<dependencies>{''.join(rows)}</dependencies>"


def source(poms):
    return Files({export.pom_path(key): content for key, content in poms.items()})


ROOT = "org.example:root:1"
OS = "<activation><os><family>mac</family></os></activation>"
PROFILE = ("<profiles><profile><id>p</id><activation><property><name>{}</name></property></activation><repositories><repository><id>x</id>"
           "<url>https://example.org/m2</url></repository></repositories></profile></profiles>")
# reason, POM of the project, one that differs little and is accepted
CASES = [
    ("unreadable", b"<project><a></project>", pom(ROOT, "<name>&eacute; &amp;</name>")),
    ("model-version", pom(ROOT).replace(b"4.0.0</modelVersion>", b"4.1.0</modelVersion>"), pom(ROOT)),
    ("environment-profile", pom(ROOT, f"<profiles><profile><id>p</id>{OS}{deps(dep('g:a:1'))}</profile></profiles>"),
     pom(ROOT, f"<profiles><profile><id>p</id>{OS}<build/></profile></profiles>")),
    ("environment-profile", pom(ROOT, f"<profiles><profile><id>p</id>{OS}<properties><v>1</v></properties></profile></profiles>"
                                      + deps(dep("g:a:${v}"))),
     pom(ROOT, f"<profiles><profile><id>p</id>{OS}<properties><v>1</v></properties></profile></profiles>" + deps(dep("g:a:1")))),
    ("environment-profile", pom(ROOT, f"<profiles><profile><id>p</id>{OS}<build/></profile><profile><id>q</id><activation>"
                                      f"<activeByDefault>true</activeByDefault></activation>{deps(dep('g:a:1'))}</profile></profiles>"),
     pom(ROOT, f"<profiles><profile><id>q</id><activation><activeByDefault>true</activeByDefault></activation>{deps(dep('g:a:1'))}"
               "</profile></profiles>")),
    ("expression", pom(ROOT, deps(dep("g:a:${java.version}"))), pom(ROOT, deps(dep("g:a:${project.version}")))),
    ("system-path", pom(ROOT, deps(dep("g:a:1", "<scope>system</scope><systemPath>${java.home}/a.jar</systemPath>"))),
     pom(ROOT, deps(dep("g:a:1", "<scope>provided</scope>")))),
    ("snapshot", pom(ROOT, deps(dep("g:a:1-SNAPSHOT"))), pom(ROOT, deps(dep("g:a:1-alpha")))),
    ("repository", pom(ROOT, "<repositories><repository><id>x</id><url>https://example.org/m2</url></repository></repositories>"),
     pom(ROOT, "<repositories><repository><id>x</id><url>https://repo.maven.apache.org/maven2</url></repository><repository><id>y</id>"
               "<url>https://example.org/m2</url><releases><enabled>false</enabled></releases></repository></repositories>")),
    ("repository", pom(ROOT, PROFILE.format("!release")), pom(ROOT, PROFILE.format("release"))),
    ("parent-range", pom(ROOT, head="<parent><groupId>g</groupId><artifactId>p</artifactId><version>[1,2]</version></parent>"),
     pom(ROOT, head="<parent><groupId>g</groupId><artifactId>p</artifactId><version>1</version></parent>")),
    ("version", pom(ROOT, deps(dep("g:a:[1,2]"), dep("g:b:12345678901"))), pom(ROOT, deps(dep("g:a:1"), dep("g:b:12345678901")))),
]


def excluded(content, store):
    try:
        export.closure(ROOT, Files({export.pom_path(ROOT): content, **store.files}), lambda item: {"poms": [], "metadata": []})
    except export.Excluded as e:
        return e.reason
    return None


def exclusions():
    a = source({"g:a:1": pom("g:a:1"), "g:p:1": pom("g:p:1")})
    for reason, bad, good in CASES:
        if (excluded(bad, a), excluded(good, a)) != (reason, None):
            raise RuntimeError(f"{reason}: {excluded(bad, a)} and {excluded(good, a)}")
    if {reason for reason, *_ in CASES} != export.REASONS.keys():
        raise RuntimeError("A reason has no case")
    print(f"{len(CASES)} exclusions, each beside a POM that is accepted")


# m:2 loses against m:1. It has a parent, and depends on what no source has.
WORLD = {ROOT: pom(ROOT, deps(dep("g:a:1"), dep("g:b:1"))), "g:a:1": pom("g:a:1", deps(dep("g:m:1"))),
         "g:b:1": pom("g:b:1", deps(dep("g:m:2"), dep("g:t:1", "<optional>true</optional>"))), "g:m:1": pom("g:m:1"),
         "g:m:2": pom("g:m:2", deps(dep("g:n:1")), "<parent><groupId>g</groupId><artifactId>p</artifactId><version>1</version></parent>"),
         "g:p:1": pom("g:p:1", "<packaging>pom</packaging>")}


def faults(lock, store, item, work):
    """The sessions of the backstop that fail, with their reports."""
    results = corpus.Outcomes([ROOT])
    real.compare_original(ROOT, lock, {**item, "real": ROOT}, store, Path(work), results)
    return {session: rows[ROOT][1:] for session, rows in results.cases.items() if rows[ROOT][0] != "agreed"}


def backstop(work):
    store = source(WORLD)
    item, lock = export.closure(ROOT, store, lambda w: corpus.lookups([w], work)[0])
    wanted = {"g:a:1", "g:b:1", "g:m:1", "g:m:2", "g:p:1"}
    if lock["files"].keys() != wanted or lock["absent"] != ["g:n:1"]:
        raise RuntimeError(f"Wrong closure: {lock}")
    if export.rebuild(lock, store) != item:
        raise RuntimeError("The lock gives another world")
    if found := faults(lock, store, item, work):
        raise RuntimeError(f"The control fails: {found}")
    print("The closure has the losing POM and its parent, and Maven asks for nothing else")
    less = {**lock, "files": {k: v for k, v in lock["files"].items() if k != "g:m:2"}}
    found = faults(less, store, item, work)
    if not all(any("g/m/2/m-2.pom" in line for line in found.get(s, [])) for s in real.SESSIONS if s.startswith("closure")):
        raise RuntimeError(f"A loser that is not in the lock was not noticed: {found}")
    print("Detected a loser that is not in the lock")
    poms = {**item["poms"], "g:b:1": {**item["poms"]["g:b:1"], "deps": item["poms"]["g:b:1"]["deps"][:0]}}
    found = faults(lock, store, {**item, "poms": poms}, work)
    if found.keys() != {s for s in real.SESSIONS if s.startswith("original")}:
        raise RuntimeError(f"A wrong translation was not noticed: {found}")
    print("Detected a dependency that the translation lost")


def refuses_another_file(work):
    store = export.Store(work)
    path = Path(work) / "files" / export.pom_path("g:a:1")
    path.parent.mkdir(parents=True)
    path.write_bytes(b"other")
    lock = {"project": "g:a:1", "root": hashlib.sha256(b"locked").hexdigest(), "files": {}, "absent": []}
    try:
        export.rebuild(lock, store)
    except RuntimeError:
        print("Refused a file with another digest")
        return
    raise RuntimeError("A file with another digest was accepted")


if __name__ == "__main__":
    exclusions()
    for test in (refuses_another_file, backstop):
        with tempfile.TemporaryDirectory() as folder:
            test(folder)
    sys.exit(0)
