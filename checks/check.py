"""Run TLC controls and compare its final result with Maven in an isolated repo."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from xml.etree import ElementTree as ET
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TLA = Path(os.environ.get("TLA_JAR", ROOT / "tla2tools.jar")).resolve()
MAVEN = Path(os.environ.get("MAVEN_HOME", ".")).resolve()


def run(*args, expected=0):
    p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if p.returncode != expected:
        raise RuntimeError(f"{args} returned {p.returncode}\n{p.stdout}")
    return p.stdout


def tlc(module, config, negative=False):
    log = run("java", "-cp", TLA, "tlc2.TLC", "-config", config + ".cfg",
              module + ".tla", expected=12 if negative else 0)
    marker = ("Invariant HighestVersionWins is violated." if negative
              else "Model checking completed. No error has been found.")
    if marker not in log:
        raise RuntimeError(log)
    print(config, marker, next(line for line in reversed(log.splitlines()) if "distinct states found" in line))


def coordinates(node, name, version=None):
    ET.SubElement(node, "groupId").text = "fixture"
    ET.SubElement(node, "artifactId").text = name
    if version is not None:
        ET.SubElement(node, "version").text = str(version)


def dependencies(parent, rows):
    if not rows:
        return
    deps = ET.SubElement(parent, "dependencies")
    for row in rows:
        dep = ET.SubElement(deps, "dependency")
        coordinates(dep, row["ga"], row["ver"])
        if row["scope"] != "unset":
            ET.SubElement(dep, "scope").text = row["scope"]
        if row["scope"] == "system":
            system_file = Path("external") / f"{row['ga']}-{row['ver']}.jar"
            system_file.parent.mkdir(exist_ok=True)
            ZipFile(system_file, "w").close()
            ET.SubElement(dep, "systemPath").text = str(system_file.resolve())
        if row.get("optional"):
            ET.SubElement(dep, "optional").text = "true"
        if row.get("excl"):
            exclusions = ET.SubElement(dep, "exclusions")
            for name in row["excl"]:
                coordinates(ET.SubElement(exclusions, "exclusion"), name)


def pom(name, version, rows, managed=None):
    project = ET.Element("project")
    ET.SubElement(project, "modelVersion").text = "4.0.0"
    coordinates(project, name, version)
    if managed:
        dependencies(ET.SubElement(project, "dependencyManagement"),
                     [dict(item, ga=k) for k, item in managed.items()])
    dependencies(project, rows)
    return ET.tostring(project)


def install(name, version, rows):
    folder = Path("repo/fixture") / name / str(version)
    folder.mkdir(parents=True)
    base = folder / f"{name}-{version}"
    Path(f"{base}.pom").write_bytes(pom(name, version, rows))
    return ZipFile(Path(f"{base}.jar"), "w")


def check_classpaths(log, world, paths):
    by_ga = {r["ga"]: r for r in world["result"]}
    preorder = [by_ga[paths[p]] for p in sorted(paths)]
    included = {"compile": {"compile", "provided", "system"}, "runtime": {"compile", "runtime"},
                "test": {"compile", "provided", "runtime", "test", "system"}}
    for kind, scopes in included.items():
        expected = [f"{r['ga']}-{r['ver']}.jar" for r in preorder if r["scope"] in scopes]
        marker = f"CP {kind} "
        actual = [line.split(marker)[1] for line in log.splitlines() if marker in line]
        if f"CP_END {kind}" not in log or actual != expected:
            raise RuntimeError(f"{kind} classpath expected {expected}, got {actual}")


def replay(world):
    classpath = os.pathsep.join(map(str, (MAVEN / "lib").glob("*.jar")))
    run("javac", "-proc:none", "-cp", classpath, "-d", ".", HERE / "Observe.java", HERE / "Harness.java")
    with install("observe", 1, []) as jar:
        for compiled in Path("fixture").glob("*.class"):
            jar.write(compiled)
        jar.write(HERE / "plugin.xml", "META-INF/maven/plugin.xml")
    for item in world["poms"]:
        install(item["ga"], item["ver"], item["deps"]).close()
    Path("pom.xml").write_bytes(pom("app", 1, world["direct"], world["managed"]))
    Path("settings.xml").write_text("<settings/>")
    expected = sorted(f"fixture:{r['ga']}:{r['ver']}:{r['scope']}" for r in world["result"])
    print(run(MAVEN / "bin/mvn", "-v").splitlines()[0])
    print([p.name for p in (MAVEN / "lib").glob("maven-resolver-impl-*.jar")])
    paths = {tuple(n["path"]): n["ga"] for n in world["winners"]}
    trails = sorted(tuple(paths[p[:i]] for i in range(1, len(p) + 1)) for p in paths)
    resolver2 = any((MAVEN / "lib").glob("maven-resolver-impl-2.*.jar"))
    skippers = ("versioned", "versionless", "false") if resolver2 else ("true", "false")
    for mode, skip in [("bf", s) for s in skippers] + [("df", "false")]:
        Path("invocation.txt").write_text(f"{MAVEN} collector={mode} skipper={skip}\n")
        Path("maven.log").unlink(missing_ok=True)
        log = run(MAVEN / "bin/mvn", "-B", "-o", "-s", "settings.xml", "-gs", "settings.xml",
                  f"-Dmaven.repo.local={Path('repo').resolve()}",
                  f"-Daether.dependencyCollector.impl={mode}",
                  f"-Daether.dependencyCollector.bf.skipper={skip}", "fixture:observe:1:tree")
        Path("maven.log").write_text(log)
        observed = sorted(line.split("OBSERVED ")[1] for line in log.splitlines() if "OBSERVED " in line)
        print(mode, skip, observed)
        actual = sorted(tuple(a.split(":")[1] for a in line.split("TRAIL ")[1].split()[1:])
                        for line in log.splitlines() if "TRAIL " in line)
        if actual != trails:
            raise RuntimeError(f"{mode}/{skip} expected paths {trails}, got {actual}")
        files = sorted(Path(line.split("SYSTEM_FILE ")[1]).resolve()
                       for line in log.splitlines() if "SYSTEM_FILE " in line)
        expected_files = sorted((Path("external") / f"{r['ga']}-{r['ver']}.jar").resolve()
                                for r in world["result"] if r["scope"] == "system")
        if files != expected_files:
            raise RuntimeError(f"Expected system files {expected_files}, got {files}")
        check_classpaths(log, world, paths)
        if observed != expected:
            raise RuntimeError(f"{mode} mismatch, expected {expected}")


def main():
    if "MAVEN_HOME" not in os.environ:
        raise SystemExit("Set MAVEN_HOME to the Maven installation directory")
    sources = [*ROOT.glob("MC_*.cfg"), *ROOT.glob("MC_*.tla"), ROOT / "Reference.tla",
               ROOT / "MavenResolution.tla", HERE / "Replay.tla"]
    for src in sources:
        if "_TTrace_" in src.name:
            continue
        shutil.copy(src, src.name)
    tlc("MC_scenario", "MC_scenario")
    tlc("MC_scenario", "MC_gotcha", negative=True)
    tlc("MC_reference", "MC_reference")
    tlc("MC_conflicts", "MC_conflicts")
    tlc("MC_scopes", "MC_scopes")
    template = Path("MC_scenario.cfg").read_text()
    cases = [("Replay", "MC_Graphs", "MatchesMaven"), ("Wide", "WideGraphs", "WideResult")]
    for case in ("ExcludedFirst", "OpenFirst", "VersionFirst", "VersionReverse"):
        cases.append((case, case, "SameWinners"))
    cases.extend([("TestToCompile", "TestToCompile", "Filtered"),
                  ("CompileToTest", "CompileToTest", "ManagedTest"),
                  ("DeepWide", "DeepWide", "DeepResult"),
                  ("CycleWide", "CycleWide", "DeepResult")])
    for case, expected in (("SystemFile", "SystemResult"), ("ProvidedFile", "ProvidedResult"),
                           ("DirectOptional", "OptionalResult"), ("NestedOptional", "NestedResult"),
                           ("ProvidedFirst", "PairResult"), ("RuntimeFirst", "PairResult")):
        cases.append((case, case, expected))
    if "REPLAY_CASE" in os.environ:
        cases = [case for case in cases if case[0] == os.environ["REPLAY_CASE"]]
        if not cases:
            raise SystemExit("Unknown REPLAY_CASE")
    for name, graphs, invariant in cases:
        Path("case.txt").write_text(name + "\n")
        for stale in ("maven.log", "pom.xml", "invocation.txt"):
            Path(stale).unlink(missing_ok=True)
        checks = [invariant] if invariant == "SameWinners" else [invariant, "SameWinners"]
        cfg = template.replace("MC_Graphs", graphs).replace(
            "MatchesMaven", "\n    ".join(checks + ["ExportResult"]))
        Path(name + ".cfg").write_text(cfg)
        tlc("Replay", name)
        replay(json.loads(Path("world.json").read_text()))
        shutil.rmtree("repo")
        Path("world.json").unlink()


if __name__ == "__main__":
    evidence = Path(os.environ["REPLAY_FAILURE_DIR"]).resolve() if "REPLAY_FAILURE_DIR" in os.environ else None
    with tempfile.TemporaryDirectory() as work:
        os.chdir(work)
        try:
            main()
        except Exception as error:
            if evidence:
                evidence.mkdir(parents=True, exist_ok=True)
                dest = Path(tempfile.mkdtemp(prefix="resolution-", dir=evidence))
                shutil.copytree(work, dest, dirs_exist_ok=True)
                (dest / "failure.txt").write_text(str(error))
                print(f"Failure evidence saved to {dest}")
            raise
