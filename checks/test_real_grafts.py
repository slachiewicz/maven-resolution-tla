"""Check checks/real_grafts.py on a made-up project, without a cache or Maven,
and that real/grafts.json fits the faults and fixtures as they are now."""
import json
import tempfile

import corpus
import real_grafts as grafts

GROUP = "org.real"


def project():
    """app needs lib, which needs util. Its parent manages core, which only
    the POM of util names."""
    raw = lambda name, version, **more: corpus.raw_pom(more, GROUP, name, version)
    poms = {f"{GROUP}:{p['a']}:{p['ver']}": p for p in (
        raw("parent", "3", managed=[f"{GROUP}:core:5"]), raw("lib", "1.4", deps=[f"{GROUP}:util:2.0"]),
        raw("util", "2.0", deps=[f"{GROUP}:core:4"]), raw("core", "4"), raw("core", "5"))}
    app = corpus.raw_pom({"parent": f"{GROUP}:parent:3", "deps": [f"{GROUP}:lib:1.4"]}, GROUP, "tool", "7")
    return grafts.complete({"app": app, "poms": poms, "modules": {}, "order": [], "files": [], "user": {}, "on": [], "off": [],
                            "available": {}, "ranges": {}, "items": {}})


def expect(what, seen, wanted):
    if seen != wanted:
        raise RuntimeError(f"{what}: {seen} instead of {wanted}")
    print(f"As expected: {what}")


def main():
    fixtures = {f["name"]: corpus.world(f) for f in corpus.load()}
    world, session = project(), "3.10.3 bf/versioned late"
    with tempfile.TemporaryDirectory() as work, grafts.default_sessions():
        run = lambda w: grafts.results([w], work)[0][session]["test"]
        plain = grafts.results([world], work)[0]
        expect("the project itself", plain[session]["test"], ["lib-1.4.jar", "util-2.0.jar", "core-5.jar"])
        # lib is declared by the project, and core managed by its parent. Neither may stand for something else.
        expect("the POMs that can stand for an artifact", grafts.scions(world, plain), [f"{GROUP}:util:2.0"])
        # a:1 needs x:[1,3), and x:2 needs y:1. util stands for x, so x:2 also needs core, which the parent manages.
        stock = {"g:x": f"{GROUP}:util:2.0"}
        made = grafts.graft(world, fixtures["range-takes-highest"], stock)
        expect("the versions of the artifact", sorted(k for k in made["poms"] if ":util:" in k),
               [f"{GROUP}:util:{v}" for v in ("2.0", "9001", "9002", "9003")])
        expect("the range", [d["ver"] for d in made["poms"]["graft:a:9001"]["deps"]], ["[9001,9003)"])
        expect("the dependencies of a graft, the own ones last", [d["a"] for d in made["poms"][f"{GROUP}:util:9002"]["deps"]], ["y", "core"])
        # a comes before lib. Its range is a hard constraint, so util:2.0 below lib cannot win.
        expect("the result of the graft", run(made), ["a-9001.jar", "util-9002.jar", "y-9001.jar", "core-5.jar", "lib-1.4.jar"])
        # The parent of the fixture's project declares x:1 and y:1, the project x:2. The real parent keeps its rule for core.
        made = grafts.graft(world, fixtures["child-replaces-inherited"], stock)
        expect("the real parent", ([d["a"] for d in made["poms"][f"{GROUP}:parent:3"]["deps"]], len(made["poms"][f"{GROUP}:parent:3"]["managed"])),
               (["util", "y"], 1))
        expect("artifacts with a list of versions but no POM",
               [ga for ga in made["available"] if not any(k.startswith(ga + ":") for k in made["poms"])], [])
        expect("the result with a parent", run(made), ["util-9002.jar", "core-5.jar", "lib-1.4.jar", "y-9001.jar"])
    expect("the project is unchanged", world, project())

    choice, planted = json.loads(grafts.CHOICE.read_text()), grafts.faults()
    known = {name for name, w in fixtures.items() if grafts.graftable(w)}
    expect("fixtures of the choice that are gone", sorted({g["fixture"] for g in choice["grafts"]} - known), [])
    expect("fixtures without a graft, and why", sorted(known - {g["fixture"] for g in choice["grafts"]}), sorted(choice["without a graft"]))
    shown = {label for g in choice["grafts"] for label in g["notices"]}
    expect("faults without a graft or a reason", sorted(planted.keys() - shown - choice["out of reach"].keys()), [])
    expect("faults of the choice that are gone", sorted((shown | choice["out of reach"].keys()) - planted.keys()), [])


if __name__ == "__main__":
    main()
