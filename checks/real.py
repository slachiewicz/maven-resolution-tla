"""Compare the model with Maven on the projects of real/selection.json.

Usage: python3 checks/real.py close CACHE RANKS     fetch and lock the worlds
       python3 checks/real.py original CACHE RANKS  Maven on the original POMs
       python3 checks/real.py check CACHE RANKS     everything, also with the model
       python3 checks/real.py versions CACHE        every version string, for checks/versions.py

RANKS is like 1-5,8. CACHE keeps every file that was ever fetched. The
hold-out needs --hold-out. checks/shards.py runs the suite "real" with the
cache in REAL_CACHE.

The original POMs are a check of the closure and the translation that does
not depend on the model. Maven gets them from a server on this machine that
notes what it does not have. A request for something that the lock does not
list as absent is a fault of the closure. Another result than from the
translated world is a fault of the translation.
"""
import argparse
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from zipfile import ZipFile

import corpus
import real_export as export

FOLDER = corpus.ROOT / "real"
SELECTION, LOCK, LIMITS = FOLDER / "selection.json", FOLDER / "lock.json", FOLDER / "limits.json"
VERSIONS = FOLDER / "versions.json"
# The default collector settings of each version.
ORIGINAL = {version: corpus.chosen(version, "default")[0] for version in corpus.VERSIONS}
SESSIONS = [f"{kind} {version} {mode}" for kind in ("closure", "original") for version, mode in ORIGINAL.items()]


def limits():
    return json.loads(LIMITS.read_text())


def engine(name):
    known = limits()[name]
    return {"timeout": known["timeout"], **({"limits": known["options"], "arguments": known["arguments"]} if "options" in known else {})}


def ranked(which):
    return [r for r in json.loads(SELECTION.read_text())["ranked"] if r["set"] == which]


def locks():
    return json.loads(LOCK.read_text()) if LOCK.exists() else {}


def fixtures(which="run"):
    """One entry per project, with the lock instead of the declarations."""
    known = locks()
    return [{"name": r["project"], "lock": known.get(r["project"], {"missing": True})} for r in ranked(which)]


# -- the closure ----------------------------------------------------------------

def close(project, store, work):
    """The lock of a project, or why it has none."""
    ask = lambda item: corpus.lookups([item], work, **engine("closure"))[0]
    try:
        item, lock = export.closure(project, store, ask, lambda text: print("  ", text, flush=True))
        # Metadata grow with time, so their bytes are kept.
        for ga in lock["files"]:
            if ga.count(":") == 1:
                target = FOLDER / "metadata" / export.metadata_path(ga)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(store.get(export.metadata_path(ga)))
        return lock
    except export.Excluded as e:
        return {"project": project, "excluded": e.reason, "detail": e.detail}
    except subprocess.TimeoutExpired:
        return {"project": project, "gave-up": "the closure did not end in time"}
    except RuntimeError as e:
        if exhausted(e):
            return {"project": project, "gave-up": f"the closure ended with {exhausted(e)}"}
        raise


def exhausted(error):
    """TLC ran into a limit of the JVM."""
    found = re.search(r"OutOfMemoryError|StackOverflowError|Java heap space|GC overhead", str(error))
    return found and found[0]


# -- the original POMs ------------------------------------------------------------

@contextmanager
def server(files, folders):
    """Serve files by path, and an empty jar or other file for each folder
    that has a POM. Yields the URL and the paths that were not found."""
    lost, empty = set(), io.BytesIO()
    ZipFile(empty, "w").close()

    class Handler(BaseHTTPRequestHandler):
        def answer(self, body):
            path = self.path.lstrip("/")
            name, _, kind = path.rpartition(".")
            wanted = name if kind == "sha1" else path
            content = files.get(wanted)
            if content is None and wanted.rpartition("/")[0] in folders and not wanted.endswith((".pom", ".xml", ".asc", ".md5", ".sha256", ".sha512")):
                content = empty.getvalue()
            if content is None:
                if kind not in ("sha1", "md5", "asc", "sha256", "sha512"):
                    lost.add(path)
                self.send_error(404)
                return
            if kind == "sha1":
                content = hashlib.sha1(content).hexdigest().encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            if body:
                self.wfile.write(content)

        def do_GET(self):
            self.answer(True)

        def do_HEAD(self):
            self.answer(False)

        def log_message(self, *args):
            pass

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{http.server_port}/", lost
    finally:
        http.shutdown()
        http.server_close()


# Some projects have a packaging that only a plugin defines, or name other extensions of the build. Maven loads those
# before it reads dependencies, but they take no part in resolving them. Those that the run set needs get a stand-in
# without content, in the version that the POM names. The value is the packaging that the extension defines. A project
# that needs another one is excluded. This list was fixed before the hold-out was run.
EXTENSIONS = {"org.apache.felix:maven-bundle-plugin": "bundle", "org.apache.maven.wagon:wagon-ssh": "",
              "org.apache.maven.wagon:wagon-ssh-external": "", "org.sonatype.central:central-publishing-maven-plugin": "",
              "org.sonatype.plugins:nexus-staging-maven-plugin": ""}
EXTENSION = re.compile(r"Unresolveable build extension: (?:Plugin )?([\w.-]+):([\w.-]+):(?:jar:)?([\w.-]+)"
                       r"|Error resolving version for plugin '([\w.-]+):([\w.-]+)'")
COMPONENTS = """<component-set><components>
<component><role>org.apache.maven.lifecycle.mapping.LifecycleMapping</role><role-hint>{0}</role-hint>
<implementation>org.apache.maven.lifecycle.mapping.DefaultLifecycleMapping</implementation></component>
<component><role>org.apache.maven.artifact.handler.ArtifactHandler</role><role-hint>{0}</role-hint>
<implementation>org.apache.maven.artifact.handler.DefaultArtifactHandler</implementation>
<configuration><type>{0}</type><extension>jar</extension><language>java</language><addedToClasspath>true</addedToClasspath></configuration>
</component></components></component-set>"""
PLAIN = ("", "jar", "pom", "war", "ear", "rar", "ejb", "maven-plugin")


def stand_in(group, name, version):
    """The files of an extension that defines its packaging and nothing else."""
    if f"{group}:{name}" not in EXTENSIONS:
        raise export.Excluded("extension", f"{group}:{name}:{version}")
    packaging = EXTENSIONS[f"{group}:{name}"]
    jar, place = io.BytesIO(), f"<groupId>{group}</groupId><artifactId>{name}</artifactId><version>{version}</version>"
    with ZipFile(jar, "w") as out:
        out.writestr("META-INF/maven/plugin.xml", f"<plugin><name>{name}</name>{place}<goalPrefix>none</goalPrefix><mojos/></plugin>")
        if packaging:
            out.writestr("META-INF/plexus/components.xml", COMPONENTS.format(packaging))
    folder = f"{group.replace('.', '/')}/{name}/{version}/{name}-{version}"
    listing = f"<metadata>{place}<versioning><release>{version}</release><versions><version>{version}</version></versions></versioning></metadata>"
    return {f"{group.replace('.', '/')}/{name}/maven-metadata.xml": listing.encode(),
            f"{folder}.pom": f"<project><modelVersion>4.0.0</modelVersion>{place}</project>".encode(), f"{folder}.jar": jar.getvalue()}


def observe_original(lock, store, version, mode, observer, work):
    """Stock Maven with the original bytes. Returns the observation, what it
    asked for in vain, the log and the extensions that got a stand-in."""
    extra, names = {}, []
    packaging = export.text(export.tree(export.locked(lock, store)[0], lock["project"]), "packaging")
    if packaging not in (*PLAIN, *EXTENSIONS.values()):
        raise export.Excluded("extension", f"packaging {packaging}")
    while True:
        seen, lost, log = run_original(lock, store, version, mode, observer, work, extra)
        # One that has no version in the POM gets version 1.
        new = sorted({f"{g or h}:{a or b}:{v or 1}" for g, a, v, h, b in EXTENSION.findall(log)} - set(names))
        if not new:
            if seen["status"] not in ("ok", "timeout") and not seen["status"].startswith("model-error"):
                # As in corpus.observe, a failed project shows its inputs without resolution.
                inputs, more, text = run_original(lock, store, version, mode, observer, work, extra, "model")
                seen = {**seen, **{k: inputs.get(k, "not observed") for k in ("effective", "management", "descriptors")}}
                lost, log = lost | more, log + text
            return seen, lost, log, names
        names += new
        for name in new:
            extra |= stand_in(*name.split(":"))


def run_original(lock, store, version, mode, observer, work, extra, goal="tree"):
    first, files = export.locked(lock, store)
    paths = {(export.pom_path if key.count(":") == 2 else export.metadata_path)(key): content for key, content in files.items()}
    folders = {path.rpartition("/")[0] for path in paths if path.endswith(".pom")}
    own = observer / "fixture/observe/1"
    paths |= {f"fixture/observe/1/{file.name}": file.read_bytes() for file in own.iterdir()} | extra
    base = Path(tempfile.mkdtemp(prefix="original-", dir=work)) / "project"
    base.mkdir()
    (base / "pom.xml").write_bytes(first)
    collector, skipper = mode.split("/")[:2]
    with server(paths, folders) as (url, lost):
        settings = base.parent / "settings.xml"
        settings.write_text(f"<settings><mirrors><mirror><id>local</id><mirrorOf>*</mirrorOf><url>{url}</url></mirror></mirrors></settings>")
        try:
            p = subprocess.run([corpus.VERSIONS[version][0] / "bin/mvn", "-B", "-s", settings, "-gs", settings,
                                f"-Dmaven.repo.local={base.parent / 'repo'}", f"-Daether.dependencyCollector.impl={collector}",
                                f"-Daether.dependencyCollector.bf.skipper={skipper}", "-Dobserve.as=w0", f"fixture:observe:1:{goal}"],
                               cwd=base, env=dict(os.environ, MAVEN_OPTS="-Xmx1500m"), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, timeout=corpus.TIMEOUT)
            log = p.stdout
        except subprocess.TimeoutExpired:
            return {"status": "timeout"}, set(), ""
    (base.parent / "maven.log").write_text(log)
    return corpus.read(log, 1, [0], lock["project"])[0], lost, log


MISSING = re.compile(r"The POM for (\S+) is missing")


def closure_faults(lock, lost, log):
    """What Maven looked for in vain although the lock does not say so."""
    known = {(export.pom_path if key.count(":") == 2 else export.metadata_path)(key) for key in lock["absent"]}
    # A dependency without a POM has no other file either.
    folders = {path.rpartition("/")[0] for path in known if path.endswith(".pom")}
    faults = {path for path in lost if path not in known and path.rpartition("/")[0] not in folders}
    for name in MISSING.findall(log):
        parts = name.split(":")
        if f"{parts[0]}:{parts[1]}:{parts[-1]}" not in lock["absent"]:
            faults.add(f"{name} without a POM")
    return sorted(faults)


def compare_original(name, lock, item, store, work, results):
    """Fill the sessions of SESSIONS."""
    for version, mode in ORIGINAL.items():
        home = corpus.VERSIONS[version][0]
        base = corpus.workspace([item], home, work, {0})
        translated = corpus.observe(base, home, mode, [item], {0})[0]
        seen, lost, log, stubs = observe_original(lock, store, version, mode, base / "repo", work)
        faults = closure_faults(lock, lost, log)
        results.facts.setdefault("stand-ins", {})[version] = stubs
        if stubs:
            print(f"Stand-ins for build extensions of {name}, {version}: {', '.join(stubs)}")
        results.judge(f"closure {version} {mode}", 0, seen, [f"not in the lock: {path}" for path in faults])
        if translated["status"] == "timeout":
            results.add(f"original {version} {mode}", 0, "timed-out")
            continue
        # Maven's local repository has only the descriptors that it read, and those of plugins.
        both = translated.get("descriptors", {}).keys() & seen.get("descriptors", {}).keys()
        cut = lambda o: {**o, "descriptors": {k: v for k, v in o.get("descriptors", {}).items() if k in both}}
        found = corpus.differing(cut(translated), cut(seen)) if seen["status"] != "timeout" else []
        found = [f for f in found if not f.startswith("session ")]
        if seen.get("siblings", []) != translated.get("siblings", []):
            found.append("the causes of the model error differ")
        results.judge(f"original {version} {mode}", 0, seen, found)


# -- everything -------------------------------------------------------------------

def features(item):
    """What the translated POMs of a world contain, as counts."""
    poms = [item["app"], *item["poms"].values()]
    rows = [d for p in poms for piece in [p, *p["profiles"]] for d in piece["deps"] + piece["managed"]]
    return {"POMs": len(item["poms"]), "parents": sum(bool(p["parent"]) for p in poms), "managed entries": sum(len(p["managed"]) for p in poms),
            "imports": sum(d["type"] == "pom" and d["scope"] == "import" for d in rows), "relocations": sum(bool(p["moved"]) for p in poms),
            "ranges": sum(d["ver"] in item["ranges"] for d in rows), "exclusions": sum(len(d["excl"]) for d in rows),
            "wildcard exclusions": sum("*" in x.values() for d in rows for x in d["excl"]), "classifiers": sum(bool(d["cls"]) for d in rows),
            "other types": sum(d["type"] not in ("", "jar", "pom") for d in rows), "optional": sum(d["optional"] for d in rows),
            "system scope": sum(d["scope"] == "system" for d in rows),
            "profiles by default or property": sum(bool(p["default"] or p["property"]) for q in poms for p in q["profiles"])}


def check(fixture, modes, store, work, only_original=False):
    """The outcomes of one project in every session."""
    name, lock = fixture["name"], fixture["lock"]
    results = corpus.Outcomes([name])
    names = SESSIONS + ([] if only_original else corpus.sessions(modes))
    if lock.get("missing"):
        raise RuntimeError(f"{name} has no lock")
    for reason, outcome in (("excluded", "excluded"), ("gave-up", "timed-out")):
        if reason in lock:
            for session in names:
                results.add(session, 0, outcome, lock[reason])
            return results
    item = {**export.rebuild(lock, store), "real": name}
    results.facts["features"] = features(item)
    try:
        compare_original(name, lock, item, store, work, results)
    except export.Excluded as e:
        results = corpus.Outcomes([name])
        results.facts["excluded"] = [e.reason, e.detail]
        for session in names:
            results.add(session, 0, "excluded", e.reason)
        return results
    if only_original:
        return results
    try:
        rest, _ = corpus.check([{"name": name, "world": item}], modes, work, limits={"tlc": engine("tlc"), "everystate": engine("everystate")})
        results.cases.update(rest.cases)
        results.facts.update(rest.facts)
    except (subprocess.TimeoutExpired, RuntimeError) as e:
        why = "TLC did not end in time" if isinstance(e, subprocess.TimeoutExpired) else exhausted(e)
        if not why:
            raise
        for session in corpus.sessions(modes):
            results.add(session, 0, "timed-out", why)
    return results


def check_all(fixtures, modes, store, folder, known):
    """All projects, one after another. What is known about a project is kept
    in folder and used again if nothing that decides it has changed."""
    folder.mkdir(parents=True, exist_ok=True)
    results = corpus.Outcomes([f["name"] for f in fixtures])
    for number, fixture in enumerate(fixtures):
        file = folder / (fixture["name"].replace(":", "_") + ".json")
        basis = {"environment": known, "lock": fixture["lock"]}
        if file.exists() and json.loads(file.read_text())["basis"] == basis:
            cases = json.loads(file.read_text())["cases"]
        else:
            start = time.time()
            with tempfile.TemporaryDirectory() as work:
                found = check(fixture, modes, store, Path(work))
            cases = {session: rows[fixture["name"]] for session, rows in found.cases.items()}
            file.write_text(json.dumps({"basis": basis, "seconds": round(time.time() - start), "facts": found.facts, "cases": cases}))
        count = corpus.Counter(row[0] for row in cases.values())
        print(f"{fixture['name']}: {corpus.summary(count)}", flush=True)
        for session, row in cases.items():
            results.add(session, number, *row)
    return results


def strings(store):
    """All version strings of the locked worlds by artifact, with the ranges."""
    found = {}
    for project, lock in locks().items():
        if "files" not in lock:
            continue
        item = export.rebuild(lock, store)
        entry = lambda ga: found.setdefault(ga, {"versions": set(), "ranges": set()})
        for key in [project, *item["poms"]]:
            entry(key.rpartition(":")[0])["versions"].add(key.rpartition(":")[2])
        for ga, known in item["available"].items():
            entry(ga)["versions"].update(known)
        for d in [d for p in [item["app"], *item["poms"].values()] for piece in [p, *p["profiles"]] for d in piece["deps"] + piece["managed"]]:
            if d["ver"] and "${" not in d["ver"]:
                entry(f"{d['g']}:{d['a']}")["ranges" if d["ver"] in item["ranges"] else "versions"].add(d["ver"])
    return {ga: {k: sorted(v) for k, v in row.items()} for ga, row in sorted(found.items())}


def numbers(text):
    found = set()
    for piece in text.split(","):
        low, _, high = piece.partition("-")
        found |= set(range(int(low), int(high or low) + 1))
    return found


def main():
    options = argparse.ArgumentParser()
    options.add_argument("action", choices=("close", "original", "check", "versions"))
    options.add_argument("cache", type=Path)
    options.add_argument("ranks", type=numbers, nargs="?", default=set())
    options.add_argument("--hold-out", action="store_true")
    options.add_argument("--keep", type=Path, help="existing directory for workspaces and logs")
    args = options.parse_args()
    store, bad = export.Store(args.cache), False
    if args.action == "versions":
        VERSIONS.write_text(json.dumps(strings(store), indent=1) + "\n")
        return
    chosen = [r for r in ranked("hold-out" if args.hold_out else "run") if r["rank"] in args.ranks]
    if {r["rank"] for r in chosen} != args.ranks:
        raise SystemExit("These ranks are not all in this set")
    for r in chosen:
        project, start = r["project"], time.time()
        print(f"== {r['rank']} {project}", flush=True)
        with tempfile.TemporaryDirectory() as scratch:
            work = args.keep.resolve() if args.keep else Path(scratch)
            if args.action == "close":
                lock = close(project, store, work)
                LOCK.write_text(json.dumps({**locks(), project: lock}, indent=1, sort_keys=True) + "\n")
                print(f"{r['rank']} {project}:", lock.get("excluded") or lock.get("gave-up") or f"{len(lock['files'])} files", lock.get("detail", ""))
            else:
                results = check({"name": project, "lock": locks()[project]}, "default", store, work, args.action == "original")
                for line in results.lines():
                    print(line[:3000])
                count = results.count()
                print(f"{r['rank']} {project}: {corpus.summary(count)}")
                bad |= bool(count["mismatched"] or count["unknown"] or count["timed-out"])
        print(f"{time.time() - start:.0f} s", flush=True)
    sys.exit(bad)


if __name__ == "__main__":
    main()
