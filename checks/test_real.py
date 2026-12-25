"""Check the exporter and the backstop of the real projects, on made-up POMs.

No network. Every reason for an exclusion has a POM, and a nearby one that is
accepted. The backstop must report a POM that the lock lacks, and a world
that says something else than the original POMs.
"""
import hashlib
from pathlib import Path
import re
import subprocess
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
# A child and its parent. The property must be defined in the POM that uses it or above it, outside of a profile.
P = "<parent><groupId>g</groupId><artifactId>p</artifactId><version>1</version></parent>"
MACHINE_NAME = "<properties><java.x>1</java.x></properties>"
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
    ("expression", pom(ROOT, deps(dep("g:a:${java.x}"), dep("g:defines:1"))), pom(ROOT, deps(dep("g:a:${java.x}")), P.replace(">p<", ">defines<"))),
    ("expression", pom(ROOT, f"<profiles><profile><id>q</id><activation><property><name>x</name></property></activation>{MACHINE_NAME}</profile>"
                             "</profiles>" + deps(dep("g:a:${java.x}"))), pom(ROOT, MACHINE_NAME + deps(dep("g:a:${java.x}")))),
    ("expression", pom(ROOT, deps(dep("g:a:${library.x}"))), pom(ROOT, deps(dep("g:a:${undefined}")))),
    ("environment-profile", pom(ROOT, f"<profiles><profile><id>p</id>{OS}<distributionManagement/></profile></profiles>"),
     pom(ROOT, f"<profiles><profile><id>p</id>{OS}<properties><v>1</v></properties><build/><reporting/><modules/><pluginRepositories/>"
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
        export.closure(ROOT, Files({export.pom_path(ROOT): content, **store.files}), lambda item: {
            "poms": [k for k in ("g:defines:1",) if any(d["a"] == "defines" for d in item["app"]["deps"]) and k not in item["poms"]], "metadata": []})
    except export.Excluded as e:
        return e.reason
    return None


def exclusions():
    a = source({"g:a:1": pom("g:a:1"), "g:p:1": pom("g:p:1"), "g:defines:1": pom("g:defines:1", MACHINE_NAME)})
    for reason, bad, good in CASES:
        if (excluded(bad, a), excluded(good, a)) != (reason, None):
            raise RuntimeError(f"{reason}: {excluded(bad, a)} and {excluded(good, a)}")
    # The last one is found when Maven reads the original POM, see extensions.
    if {reason for reason, *_ in CASES} | {"extension"} != export.REASONS.keys():
        raise RuntimeError("A reason has no case")
    print(f"{len(CASES)} exclusions, each beside a POM that is accepted")


NAMES = """public class Names {
    public static void main(String[] a) { System.getProperties().stringPropertyNames().forEach(System.out::println); }
}"""


def machine_names(work):
    """Every name that Java sets, or the start script of a Maven, counts as one of the machine."""
    source = Path(work) / "Names.java"
    source.write_text(NAMES)
    names = set(subprocess.run(["java", source], check=True, stdout=subprocess.PIPE, text=True).stdout.split())
    for home, *_ in corpus.VERSIONS.values():
        names |= set(re.findall(r"-D([\w.]+)=", (home / "bin/mvn").read_text()))
    unknown = sorted(n for n in names if not export.MACHINE.fullmatch(n))
    if len(names) < 30 or unknown:
        raise RuntimeError(f"Not known as names of the machine: {unknown}")
    print(f"{len(names)} names of system properties are known")


def plugin(name):
    group, artifact = name.split(":")
    return (f"<packaging>{{}}</packaging><build><plugins><plugin><groupId>{group}</groupId><artifactId>{artifact}</artifactId><version>1</version>"
            "<extensions>true</extensions></plugin></plugins></build>")


def extensions(work):
    """An extension on the list gets a stand-in, any other excludes the
    project, and so does a packaging that none on the list defines."""
    bundle, own = plugin("org.apache.felix:maven-bundle-plugin"), plugin("org.example:other-plugin")
    for content, wanted in ((bundle.format("bundle"), None), (own.format("jar"), "extension"), (bundle.format("other"), "extension")):
        store = source({ROOT: pom(ROOT, content)})
        _, lock = export.closure(ROOT, store, lambda item: {"poms": [], "metadata": []})
        results = real.check({"name": ROOT, "lock": lock}, "default", store, Path(work), only_original=True)
        rows = [rows[ROOT] for rows in results.cases.values()]
        if rows != ([["agreed"]] * len(rows) if wanted is None else [["excluded", wanted]] * len(rows)) or not rows:
            raise RuntimeError(f"{content}: {rows}")
    print("A build extension outside the list excludes, one on it does not")


# m:2 loses against m:1. It has a parent, and depends on what no source has.
WORLD = {ROOT: pom(ROOT, deps(dep("g:a:1"), dep("g:b:1"))), 
         # An active profile of the machine that the translation leaves out, because nothing uses its property.
         "g:a:1": pom("g:a:1", deps(dep("g:m:1")) + "<profiles><profile><id>p</id><activation><jdk>[1.8,)</jdk></activation>"
                               "<properties><unused>1</unused></properties><build/></profile></profiles>"),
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
    if lock["unread"] != ["g:a:1: p sets unused"]:
        raise RuntimeError(f"The lock does not name the profile that was left out: {lock['unread']}")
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
    for test in (machine_names, refuses_another_file, extensions, backstop):
        with tempfile.TemporaryDirectory() as folder:
            test(folder)
    sys.exit(0)
