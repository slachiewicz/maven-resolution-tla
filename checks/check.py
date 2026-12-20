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
MAVEN = Path(os.environ["MAVEN_HOME"]).resolve()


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
    print(config, marker, next(line for line in log.splitlines() if "distinct states found" in line))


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


def replay(world):
    classpath = os.pathsep.join(map(str, (MAVEN / "lib").glob("*.jar")))
    run("javac", "-proc:none", "-cp", classpath, "-d", ".", HERE / "Observe.java")
    with install("observe", 1, []) as jar:
        jar.write("fixture/Observe.class")
        jar.write(HERE / "plugin.xml", "META-INF/maven/plugin.xml")
    for item in world["poms"]:
        install(item["ga"], item["ver"], item["deps"]).close()
    Path("pom.xml").write_bytes(pom("app", 1, world["direct"], world["managed"]))
    Path("settings.xml").write_text("<settings/>")
    expected = sorted(f"fixture:{r['ga']}:{r['ver']}:{r['scope']}" for r in world["result"])
    print(run(MAVEN / "bin/mvn", "-v").splitlines()[0])
    print([p.name for p in (MAVEN / "lib").glob("maven-resolver-impl-*.jar")])
    for mode, skip in (("bf", "true"), ("bf", "false"), ("df", "false")):
        log = run(MAVEN / "bin/mvn", "-B", "-o", "-s", "settings.xml", "-gs", "settings.xml",
                  f"-Dmaven.repo.local={Path('repo').resolve()}",
                  f"-Daether.dependencyCollector.impl={mode}",
                  f"-Daether.dependencyCollector.bf.skipper={skip}", "fixture:observe:1:tree")
        observed = sorted(line.split("OBSERVED ")[1] for line in log.splitlines() if "OBSERVED " in line)
        print(mode, skip, observed)
        if observed != expected:
            raise RuntimeError(f"{mode} mismatch, expected {expected}")


def main():
    for src in [*ROOT.glob("MC_*.*"), ROOT / "MavenResolution.tla", HERE / "Replay.tla"]:
        shutil.copy(src, src.name)
    tlc("MC_scenario", "MC_scenario")
    tlc("MC_scenario", "MC_gotcha", negative=True)
    tlc("MC_small", "MC_small")
    template = Path("MC_scenario.cfg").read_text()
    for name, graphs, invariant in (("Replay", "MC_Graphs", "MatchesMaven"),
                                     ("Wide", "WideGraphs", "WideResult")):
        cfg = template.replace("MC_Graphs", graphs).replace("MatchesMaven", invariant + "\n    ExportResult")
        Path(name + ".cfg").write_text(cfg)
        tlc("Replay", name)
        replay(json.loads(Path("world.json").read_text()))
        shutil.rmtree("repo")
        Path("world.json").unlink()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        os.chdir(work)
        main()
