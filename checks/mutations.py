"""Prove that the checks detect faults in the models.

The first three mutate MavenResolution.tla and must violate SameWinners. The
others mutate Resolver.tla, Effective.tla or Predict.tla and must break the named fixture's hand-derived
expectation. The last ones give the harness a Maven log that does not fit the
model's result, or a wrong expectation, which corpus.py must report.
"""
from concurrent.futures import ThreadPoolExecutor
import contextlib
import io
import os
from pathlib import Path
import shutil
import tempfile

import corpus
from check import HERE, ROOT, TLA, run


def check_fault(label, before, after, graph="VersionReverse"):
    with tempfile.TemporaryDirectory() as work:
        for name in ("MC_scenario.tla", "Reference.tla"):
            shutil.copy(ROOT / name, work)
        shutil.copy(HERE / "Replay.tla", work)
        model = (ROOT / "MavenResolution.tla").read_text()
        if model.count(before) != 1:
            raise RuntimeError(f"Stale mutation: {label}")
        Path(work, "MavenResolution.tla").write_text(model.replace(before, after))
        Path(work, "Replay.cfg").write_text(f"""CONSTANTS
    GA <- MC_GA
    Ver <- MC_Ver
    Graphs <- {graph}
SPECIFICATION Spec
INVARIANT SameWinners
""")
        original = Path.cwd()
        try:
            os.chdir(work)
            log = run("java", "-cp", TLA, "tlc2.TLC", "Replay.tla", expected=12)
        finally:
            os.chdir(original)
        if "Invariant SameWinners is violated." not in log:
            raise RuntimeError(log)
        print(f"Detected {label}")


# label, text, replacement, fixture that must notice
RESOLVER_FAULTS = [
    ("managed scope derived from the parent", "IF r.mscope THEN r.scope", "IF FALSE THEN r.scope",
     "managed-compile-below-test"),
    ("managed scope keeps the local path", 'IF scope # "" /\\ scope # "system" THEN ""', 'IF FALSE THEN ""',
     "system-managed-back-to-compile"),
    ("management applied to direct dependencies", "far   == mgr.depth >= 2", "far   == mgr.depth >= 1",
     "managed-scope-leaves-direct-alone"),
    ("missing system file accepted", 'arts[n].file \\notin Elems(w.files)', "FALSE", "system-file-missing"),
    ("system dependency expanded", 'leaf  == m.d.path # ""', "leaf  == FALSE", "system-file-present"),
    ("lost local path allows expansion", 'deps   == IF m.d.path # "" \\/', "deps   == IF",
     "descriptor-hides-system-file"),
    ("system scope not final for the winner", 'IF winner # 0 /\\ nodes[winner].scope = "system" THEN "system"',
     'IF FALSE THEN "system"', "system-wins-tie"),
    ("losers still contribute scopes", "=> st.won[nodes[p].key] \\in {0, p})\n\n\\* NearestV",
     "=> TRUE)\n\n\\* NearestV", "losing-parent-does-not-widen"),
    ("2.0.27 sorts cycles like 1.9.27", 'IF session.resolver = 1 THEN {}', "IF TRUE THEN {}",
     "cycle-hides-wider-scope"),
    ("id without winner drops its nodes", "won[nodes[p].key] \\in {0, p})\nKept",
     "won[nodes[p].key] = p)\nKept", "cycle-id-without-winner"),
    ("df never reuses a child list", "hits  == PoolHits(session, st, key, below.mgr, below.sets)", "hits  == <<>>",
     "cycle-child-list-shared"),
    ("descriptors cached with the local path", "!.path = answer.path", "!.path = @",
     "system-hides-descriptor"),
    ("versioned skips other versions", 'session.skipper = "ga"', 'session.skipper \\in {"ga", "gav"}',
     "system-hides-descriptor"),
    ("classifier left out of the identity", "Handler(d.type).ext, d.cls>>", "Handler(d.type).ext>>",
     "classifiers-coexist"),
    ("test-jar without its classifier", 'java("jar", "tests")', 'java("jar", "")', "type-and-classifier-same-id"),
    ("war expanded", "onPath |-> FALSE, fat |-> TRUE]", "onPath |-> FALSE, fat |-> FALSE]", "war-is-opaque"),
    ("wildcard exclusion taken literally", 'x.g \\in {"*", d.g} /\\ x.a \\in {"*", d.a}', "x.g = d.g /\\ x.a = d.a",
     "exclude-everything"),
    ("lowest version of a range wins", "w.items[y.node.version]) > 0", "w.items[y.node.version]) < 0",
     "range-takes-highest"),
    ("range is only a preference", "ok(y) == \\A r \\in all :", "ok(y) == \\E r \\in all \\cup {<<>>} : r = <<>> \\/",
     "contradicting-constraints"),
    ("ranges not exempt from the version skipper", "exempt == session.resolver = 2 /\\", "exempt == FALSE /\\",
     "range-winner-loses-children"),
    ("range answers only for itself", "IN IF Len(c) > 1 THEN AddAnswers", "IN IF FALSE THEN AddAnswers",
     "range-leaks-into-plain-version"),
    ("selector not run after a relocation", "THEN IF ~Selects(ctx, d) THEN st", "THEN IF FALSE THEN st",
     "exclusion-of-relocation-target"),
    ("conflict groups not merged", "keys |-> {Key(d)} \\cup from", "keys |-> {Key(d)}",
     "relocation-joins-conflict-groups"),
    ("1.9.27 continues after a relocated version", "IN IF moves /\\ session.resolver = 1 THEN next",
     "IN IF FALSE THEN next", "range-with-relocated-version"),
    ("failure of another version", "@ \\cup {<<why, Label(d)>>}", '@ \\cup {<<why, Name(d) \\o ":1">>}',
     "range-without-match"),
    ("conflict among other artifacts", "THEN {} ELSE {Name(nodes[items[i].node].d) : i \\in DOMAIN items}",
     "THEN {} ELSE {Name(nodes[i].d) : i \\in DOMAIN nodes}", "contradicting-constraints"),
    ("system file blamed on every artifact", '{<<"unresolved", Label(arts[n])>> : n \\in lost}',
     '{<<"unresolved", Label(arts[n])>> : n \\in DOMAIN arts}', "system-file-missing"),
    ("classic manager collects below the root", 'IF session.manager = "classic" THEN [same', "IF FALSE THEN [same",
     "intermediate-management"),
    ("transitive manager stops at the root", 'IF session.manager = "classic" THEN [same', "IF TRUE THEN [same",
     "intermediate-management"),
    ("2.0.27 applies rules to the POM's own dependencies", "THEN all - 1 ELSE all", "THEN all ELSE all",
     "intermediate-management-of-own-dependency"),
    ("inner rule wins in 1.9.27", "Over(old.ver, new.ver)", "Over(new.ver, old.ver)", "outer-intermediate-management-wins"),
    ("inner rule wins in 2.0.27", 'Without(new.ver, Known(mgr, "ver"))', "new.ver", "outer-intermediate-management-wins"),
    ("2.0.27 collects scopes below the root", 'scope |-> [x \\in {} |-> ""], optional', "scope |-> new.scope, optional",
     "intermediate-scope"),
    ("1.9.27 ignores scopes below the root", "Over(old.scope, new.scope)", "old.scope", "intermediate-compile-below-test"),
    ("exclusions of the root only", "n \\in DOMAIN mgr.layers : key", "n \\in {1} : key", "intermediate-exclusion"),
    ("1.9.27 drops exclusions for a key of a higher level", "k \\in {x \\in DOMAIN new.excl", "k \\in {x \\in fresh",
     "managed-exclusions-of-two-levels"),
    ("1.9.27 does not share exclusion sets", 'session.manager = "transitive" /\\ session.resolver = 1',
     'session.manager = "transitive" /\\ session.resolver = 0', "managed-exclusion-after-sibling"),
    ("system paths only from above", 'Rule(mgr, "path", key, all)', 'Rule(mgr, "path", key, above)',
     "intermediate-system-path-of-own-dependency"),
    ("pool not asked with the parent's manager", "early  == IF session.resolver = 1 THEN", "early  == IF TRUE THEN",
     "shared-list-with-other-manager"),
    ("2.0.27 always derives a new manager", "IF mgr.depth >= 2 /\\ Empty(layer)", "IF FALSE /\\ Empty(layer)",
     "cycle-child-list-with-both-managers"),
    ("depth left out of equals", "ELSE <<mgr.depth, Content", "ELSE <<0, Content", "cycle-child-list-with-both-managers"),
    ("children managed after a version relocation", "raw, keep)\n         IN Enqueue", "raw, FALSE)\n         IN Enqueue",
     "version-relocation-hides-management"),
    ("version relocation reaches grandchildren", "q.ctx, {}, FALSE, c, s)", "q.ctx, {}, TRUE, c, s)", "version-relocation-below"),
    ("managed winner keeps its former scope", "~target /\\ r.key", "~target /\\ ~r.mscope /\\ r.key",
     "managed-scope-widened-through-relocation"),
    ("managed optional ignored", "!.optional = @ \\/ (far", "!.optional = @ \\/ (FALSE", "managed-optional-relocated"),
]

# The same for Effective.tla.
EFFECTIVE_FAULTS = [
    ("parent wins over child", "!.deps = MergeLists(@, up.deps, FALSE)", "!.deps = MergeLists(@, up.deps, TRUE)",
     "child-replaces-inherited"),
    ("first duplicate wins", "Unique(list) == AddAll(<<>>, list, TRUE)", "Unique(list) == AddAll(<<>>, list, FALSE)",
     "duplicate-in-descriptor"),
    ("duplicates allowed in 3.10.3", 'IF Rejected(session, w, pom, kind) THEN {"duplicate"}', 'IF FALSE THEN {"duplicate"}',
     "duplicate-last-wins"),
    ("external parents checked strictly", "/\\ pom = w.app \\/ \\E id \\in DOMAIN w.modules : w.modules[id] = pom",
     "/\\ TRUE", "duplicate-in-external-parent"),
    ("parent properties win", "!.props = Over(up.props, @), !.errors", "!.props = Over(@, up.props), !.errors",
     "child-property-in-parent-expression"),
    ("command line after the POM", 'visible /\\ kind # "descriptor" THEN', "FALSE THEN", "command-line-beats-pom"),
    ("command line first in descriptors", 'visible /\\ kind # "descriptor" THEN', "visible THEN",
     "command-line-after-descriptor"),
    ("3.10.3 fills descriptors from the command line", "\\/ session.resolver = 1 \\/ Safe(name)", "\\/ TRUE",
     "command-line-fills-descriptor"),
    ("no name is safe", 'name \\in {"revision", "changelist", "sha1"} \\/', "", "revision-fills-descriptor"),
    ("later import wins", "[managed |-> one.managed \\o others.managed", "[managed |-> others.managed \\o one.managed",
     "import-first-wins"),
    ("import wins over own", "AddAll(Unique(own), got.managed, FALSE)", "AddAll(Unique(own), got.managed, TRUE)",
     "own-management-beats-import"),
    ("import never rebuilds the list", "AddAll(Unique(own), got.managed, FALSE)", "AddAll(own, got.managed, FALSE)",
     "duplicate-management-with-import"),
    ("import cycle ignored", 'errors |-> {"import-cycle"}', "errors |-> {}", "import-cycle"),
    ("managed scope not filled in", "!.scope = IF @ = \"\" THEN x.scope ELSE @", "!.scope = @", "management-fills-scope"),
    ("managed scope overrides", "!.scope = IF @ = \"\" THEN x.scope ELSE @",
     "!.scope = IF x.scope # \"\" THEN x.scope ELSE @", "management-keeps-scope"),
    ("missing version accepted", "Invalid(d, kind) ==\n    \\/ d.ver = \"\"", "Invalid(d, kind) ==", "version-missing"),
    ("system path not checked", "BadPath(d) == (d.scope = \"system\") # (d.path # \"\")", "BadPath(d) == FALSE",
     "managed-path-on-compile"),
    ("default profiles always active", "IF picked # <<>> THEN picked ELSE", "picked \\o", "default-profile-displaced"),
    ("profile is the weaker source", "!.deps = MergeLists(@, p.deps, TRUE)", "!.deps = MergeLists(@, p.deps, FALSE)",
     "profile-replaces-dependency"),
    ("profile ids reach descriptors", 'on  == IF kind = "project" THEN', "on  == IF TRUE THEN",
     "profile-id-does-not-reach-descriptor"),
    ("missing parent does not stop the build", "errors |-> IF Stopped(m) THEN m.errors", "errors |-> IF FALSE THEN m.errors",
     "parent-missing-hides-invalid"),
    ("missing parent does not stop the BOM", "ELSE IF Stopped(bom) THEN", "ELSE IF FALSE THEN",
     "import-parent-missing-hides-nested"),
    ("missing parent hides raw errors", "errors |-> IF Stopped(m) THEN m.errors", 'errors |-> IF Stopped(m) THEN {"parent"}',
     "parent-missing-after-duplicate"),
    ("missing parent of a BOM stops the project", "ELSE m.errors \\cup got.errors \\cup (IF bad = {} THEN",
     'ELSE m.errors \\cup got.errors \\cup (IF bad = {} \\/ "parent" \\in got.errors THEN', "import-parent-missing"),
    ("other modules ignored", "found(n) == LET e ==", "found(n) == LET e == {} \\cap", "reactor-sibling-invalid"),
    ("other modules ignored after a missing parent", 'IN IF repeats(n) THEN e ELSE e \\ {"duplicate"}',
     'IN IF repeats(n) THEN e ELSE e \\ {"duplicate", "parent"}', "reactor-sibling-parent-missing"),
    ("parent validated for every child", "(Ancestors(w, pom(n)) \\ read(n))", "Ancestors(w, pom(n))", "reactor-parent-read-once"),
    ("parent validated for no child", "(Ancestors(w, pom(n)) \\ read(n))", "{}", "reactor-parent-read-once"),
    ("import finds a module without parent", "\\/ ~Stopped(Assemble(session, w, w.modules[id], \"project\"))", "\\/ TRUE",
     "reactor-bom-with-missing-parent"),
    ("descriptors never use a cached BOM", "id \\notin Cached(session, w) THEN", "TRUE THEN", "bom-cached-by-module"),
    ("3.10.3 shares cached BOMs too", "IF session.resolver = 2 \\/", "IF FALSE \\/", "bom-cached-with-revision"),
    ("every BOM of a project is cached", "kind = \"descriptor\" /\\ id \\notin Cached(session, w) THEN",
     "kind = \"descriptor\" /\\ session.resolver = 2 THEN", "bom-cached-by-no-module"),
    ("cache without nested BOMs", "ELSE Reached(session, w, UNION {{Id(d) : d \\in {x \\in Set(bom(id).managed)",
     "ELSE Reached(session, w, UNION {{Id(d) : d \\in {x \\in {}", "bom-cached-through-bom"),
    ("cached BOM only for direct imports", "id \\notin Cached(session, w) THEN",
     "(id \\notin Cached(session, w) \\/ Cardinality(chain) > 1) THEN", "bom-cached-below-descriptor"),
    ("repository wins over the reactor", "IF id \\in DOMAIN w.modules THEN w.modules[id] ELSE w.poms[id]",
     "IF id \\in DOMAIN w.poms THEN w.poms[id] ELSE w.modules[id]", "import-of-reactor-module"),
    ("BOMs not validated", "(IF wrong = {} THEN", "(IF TRUE THEN", "import-bom-invalid"),
    ("BOM validated without management", "Faults(Complete(bom.deps, r.managed)", "Faults(bom.deps",
     "import-bom-manages-its-dependency"),
    ("BOM validated before its imports", "Faults(Complete(bom.deps, r.managed)", "Faults(Complete(bom.deps, bom.managed)",
     "import-bom-dependency-managed-by-import"),
    ("BOM validated like a project", "r.managed), r.managed, inner)", "r.managed), r.managed, \"project\")",
     "import-bom-unresolved-expression"),
    ("failing BOM still manages", "managed |-> IF errors = {} THEN r.managed", "managed |-> IF TRUE THEN r.managed",
     "import-bom-failing-beside-a-good-one"),
]

# The same for checks/Predict.tla.
PREDICT_FAULTS = [
    ("module relocated", "e.errors = {} /\\ ~reactor THEN", "e.errors = {} THEN", "relocation-in-reactor-module"),
    ("target module relocated again", "e.errors = {} /\\ ~reactor THEN", "e.errors = {} THEN", "relocation-to-reactor-module"),
    ("no relocation in a world with modules", "e.errors = {} /\\ ~reactor THEN", "e.errors = {} /\\ DOMAIN w.modules = {} THEN",
     "relocation-beside-reactor-module"),
]

# The same for Certificate.tla, which must refute a wrong set of winners.
CERTIFICATE_FAULTS = [
    ("later declaration wins a tie", "IN Choose(session, w, [i \\in DOMAIN first |->",
     "IN Choose(session, w, [j \\in DOMAIN first |-> LET i == Len(first) + 1 - j IN"),
    ("deepest candidate wins", "ELSE x.depth < y.depth", "ELSE x.depth > y.depth"),
    ("classifier left out of the identity", "Handler(d.type).ext, d.cls>>", 'Handler(d.type).ext, "">>'),
    ("range is only a preference", "ok(y) == \\A r \\in all :", "ok(y) == \\E r \\in all \\cup {<<>>} : r = <<>> \\/"),
]


def mutate(module, before, after, label):
    model = (ROOT / module).read_text()
    if model.count(before) != 1:
        raise RuntimeError(f"Stale mutation: {label}")
    return {Path(module).name: model.replace(before, after)}


def check_resolver_faults():
    fixtures = {f["name"]: f for f in corpus.load()}
    faults = [("Resolver.tla", *f) for f in RESOLVER_FAULTS] + [("Effective.tla", *f) for f in EFFECTIVE_FAULTS]
    faults += [("checks/Predict.tla", *f) for f in PREDICT_FAULTS]
    with tempfile.TemporaryDirectory() as work:

        def detected(fault):
            module, label, before, after, name = fault
            fixture = fixtures[name]
            faulty = corpus.predict([corpus.world(fixture)], "tlc", work, mutate(module, before, after, label))
            return bool(corpus.unexpected([fixture], faulty))

        with ThreadPoolExecutor(os.cpu_count()) as pool:
            for (module, label, *_, name), noticed in zip(faults, pool.map(detected, faults)):
                if not noticed:
                    raise RuntimeError(f"{name} did not detect: {label}")
                print(f"Detected {label} in {module} by {name}")
        worlds = [corpus.world(f) for f in fixtures.values()]
        for label, before, after in CERTIFICATE_FAULTS:
            faulty = corpus.predict(worlds, "tlc", work, mutate("Resolver.tla", before, after, label))
            refuted = sum(p["certificate"] == "refuted" for p in faulty)
            if not refuted:
                raise RuntimeError(f"Certificate.tla did not detect: {label}")
            print(f"Refuted {label} ({refuted} fixtures)")


def invalid_pom(message, world=0, module="app"):
    """The end of a Maven log for a world with one model error."""
    return "\n".join(("[ERROR] [ERROR] Some problems were encountered while processing the POMs:",
                      f"[ERROR] {message} @ ", "[ERROR] The build could not read 1 project -> [Help 1]", "[ERROR] ",
                      f"[ERROR]   The project w{world}:{module}:1 (/w{world}/pom.xml) has 1 error", f"[ERROR]     {message} @ ",
                      "[ERROR] ", "[ERROR] To see the full stack trace of the errors, re-run Maven with the -e switch."))


NO_VERSION = "'dependencies.dependency.version' for w0:x:jar is missing."
NO_BOM = "Non-resolvable import POM: w0:m:pom:1 (absent)"


def descriptors(*poms):
    """What the observer reports for POMs of world 0, each with the lines of
    its effective model."""
    return "\n".join("[INFO] " + line for line in ("DESCRIPTORS w0:app", *poms, "DESCRIPTORS_END w0"))


def missing_file(artifact="d", version="1", known="a:1 ok"):
    """The log of system-file-missing as world 0, with a chosen artifact in
    the failure, a chosen version of a in the effective model and a chosen
    result for the descriptor of a."""
    return "\n".join(("[INFO] MODEL w0:app", f"[INFO] EFFECTIVE w0|a|jar||{version}|compile|||false",
                      "[INFO] EFFECTIVE w0|d|jar||1|system|gone.jar||false", "[INFO] MODEL_END w0",
                      descriptors(f"DESCRIPTOR w0:{known}", "DESCRIPTOR w0:d:1 ok",
                                  "DECLARED w0|x|jar||1|compile|||false", "DESCRIPTOR w0:x:1 ok"),
                      "[ERROR] Failed to execute goal on project app: Could not resolve dependencies for project w0:app:jar:1",
                      f"[ERROR] dependency: w0:{artifact}:jar:1 (system)",
                      f"[ERROR] \tCould not find artifact w0:{artifact}:jar:1 at specified path /files/w0/gone.jar",
                      "[ERROR] -> [Help 1]"))


def duplicated(effective="w0", artifact="w0", trail="w0", published="w0", version="2", optional="false", unread=()):
    """The log of duplicate-in-external-parent as world 0. The first arguments
    are the groups printed for x. published, version and optional describe x
    in the descriptor of p, which the project does not depend on. The POMs in
    unread are missing from the log."""
    lines = ["MODEL w0:app", "EFFECTIVE w0|a|jar||1|compile|||false", f"EFFECTIVE {effective}|x|jar||2|compile|||false", "MODEL_END w0",
             "BEGIN w0:app"]
    lines += [f"CP {kind} {jar}" for kind in corpus.KINDS for jar in ("a-1.jar", "x-2.jar")]
    lines += ["DIRTY a:1 compile false false -", "DIRTY x:2 compile false false -",
              "ARTIFACT w0|a|1|jar||compile|w0:app:jar:1 w0:a:jar:1",
              f"ARTIFACT {artifact}|x|2|jar||compile|w0:app:jar:1 {trail}:x:jar:2", "END w0"]
    poms = [f"DESCRIPTOR w0:{name} ok" for name in ("a:1", "x:1", "x:2") if name not in unread]
    poms += ["DESCRIPTOR w0:p:1 ok", f"DECLARED {published}|x|jar||{version}|compile|||{optional}"]
    return "\n".join("[INFO] " + line for line in lines) + "\n" + descriptors(*poms)


# label, fixture, log of the control, log that must be reported
HARNESS_FAULTS = [
    ("another model error", "version-missing",
     invalid_pom("'dependencies.dependency.version' for w0:x:jar is missing."), invalid_pom("'artifactId' is missing.")),
    ("a missing BOM taken for a missing parent", "import-missing",
     invalid_pom("Non-resolvable import POM: w0:m:pom:1 (absent)"),
     invalid_pom("Non-resolvable parent POM for w0:app:1: w0:p:pom:1 (absent)")),
    ("a missing BOM of another world in the reactor", "import-missing",
     invalid_pom("Non-resolvable import POM: w0:m:pom:1 (absent)"),
     invalid_pom("Non-resolvable import POM: w7:m:pom:1 (absent)", 7)),
    ("an error about an artifact of another world", "import-missing",
     invalid_pom("Non-resolvable import POM: w0:m:pom:1 (absent)"),
     invalid_pom("Non-resolvable import POM: w7:m:pom:1 (absent)")),
    ("another cause in a module", "reactor-sibling-invalid", invalid_pom(NO_VERSION, module="s"), invalid_pom(NO_BOM, module="s")),
    ("the cause in another module", "reactor-sibling-invalid", invalid_pom(NO_VERSION, module="s"), invalid_pom(NO_VERSION, module="t")),
    ("a lost cause of a module", "reactor-app-and-sibling-invalid",
     invalid_pom(NO_VERSION) + "\n" + invalid_pom(NO_BOM, module="s"), invalid_pom(NO_VERSION)),
    ("another missing artifact", "system-file-missing", missing_file(), missing_file("zzz")),
    ("another effective model of a failed world", "system-file-missing", missing_file(), missing_file(version="2")),
    ("another descriptor", "duplicate-in-external-parent", duplicated(), duplicated(version="1")),
    ("an optional dependency of a descriptor", "duplicate-in-external-parent", duplicated(), duplicated(optional="true")),
    ("a descriptor with a dependency of another world", "duplicate-in-external-parent", duplicated(), duplicated(published="w7")),
    ("a descriptor that was not read", "duplicate-in-external-parent", duplicated(), duplicated(unread=["x:1"])),
    ("a descriptor ignored as invalid", "system-file-missing", missing_file(), missing_file(known="a:1 invalid")),
    ("a descriptor that is relocated", "system-file-missing", missing_file(), missing_file(known="a:1 moved w0:d:1")),
    ("a declaration of another world", "duplicate-in-external-parent", duplicated(), duplicated(effective="w7")),
    ("an artifact of another world", "duplicate-in-external-parent", duplicated(), duplicated(artifact="w7")),
    ("a path through another world", "duplicate-in-external-parent", duplicated(), duplicated(trail="w7")),
]


def check_timing_faults(prediction):
    """The world has several allowed results. Everything that does not depend
    on timing must still be compared."""
    allowed = [corpus.normalize(prediction["3.10.3", "bf/versioned", t]) for t in corpus.TIMINGS]
    if all(a == allowed[0] for a in allowed):
        raise RuntimeError("range-answer-race does not depend on timing")
    wrong = lambda rows: [[*r[:4], r[4] + "-WRONG", *r[5:]] for r in rows]
    seen = allowed[-1]
    unknown = [["x:0", "compile", False]]
    for label, observation, expected in (
            ("control", seen, (False, False)),
            ("another effective model", {**seen, "effective": wrong(seen["effective"])}, (True, False)),
            ("another management", {**seen, "management": [*seen["management"], ["g", "x"]]}, (True, False)),
            ("another descriptor", {**seen, "descriptors": {}}, (True, False)),
            ("another collected graph", {**seen, "dirty": unknown}, (False, True))):
        found, mixed = corpus.judge(allowed, observation)
        if (bool(found), mixed) != expected:
            raise RuntimeError(f"Harness and {label} in range-answer-race: {found}, {mixed}")
        if label != "control":
            print(f"Harness reports {label} in range-answer-race")


def check_isolation():
    """An invalid POM that nobody predicted must not hide the other worlds of
    its reactor, whether it is part of the run or not. Maven is replaced by a
    function that rejects a reactor with w1."""
    def maven(base, home, mode, item, target, goal="tree"):
        if target[0] == "-f":
            return invalid_pom(NO_VERSION.replace("w0", "w1"), 1)
        if "<module>w1</module>" in (base / "pom.xml").read_text():
            return invalid_pom(NO_VERSION.replace("w0", "w1"), 1)
        return "\n".join(f"[INFO] {tag} {name}:app" for name in target[1].split(",") for tag in ("BEGIN", "END"))

    original, corpus.maven = corpus.maven, maven
    try:
        for users in (({}, {}, {}), ({}, {"v": "1"}, {}), ({}, {"v": "1"}, {"v": "1"})):
            with tempfile.TemporaryDirectory() as work:
                Path(work, "pom.xml").write_text(
                    "<project><modules>" + "".join(f"<module>w{n}</module>" for n in range(3)) + "</modules></project>")
                worlds = [{"user": user, "on": [], "off": []} for user in users]
                seen = [o["status"] for o in corpus.observe(Path(work), None, "bf/true", worlds, set())]
            if seen != ["ok", "model-error/invalid", "ok"]:
                raise RuntimeError(f"Harness and an unexpected invalid POM: {seen}")
    finally:
        corpus.maven = original
    print("Harness isolates an unexpected invalid POM")


def check_stages():
    """Maven and the Resolver alone must agree in every stage, and the first
    one that differs is named."""
    seen = {"status": "ok", **{f: ["same"] for _, part in corpus.STAGES for f in part if f != "status"}}
    if corpus.stage(seen, dict(seen)):
        raise RuntimeError("Harness and equal observations")
    for number, (name, fields) in enumerate(corpus.STAGES):
        for field in fields:
            # Later stages differ too, as they would in a real run.
            other = {**seen, **{f: "other" for _, part in corpus.STAGES[number + 1:] for f in part if f != "status"}, field: "other"}
            if corpus.stage(seen, other) not in (name, "transformation" if field == "status" else name):
                raise RuntimeError(f"Harness and another {field}: {corpus.stage(seen, other)}")
        print(f"Harness reports a difference between Maven and Resolver in {name}")


def check_expectation_faults(fixture, prediction):
    """A wrong expectation is no mismatch of Maven or the harness, and still
    fails the run. Maven and the harness are replaced by functions that observe
    what the model predicts, or one jar more."""
    right = fixture["expected"]
    wrong = {**fixture, "expected": {**right, "test": right["test"] + " z-1"}}
    version_of = {home: version for version, (home, _, _) in corpus.VERSIONS.items()}

    def observed(version, mode, broken):
        seen = corpus.normalize(prediction[version, mode, "late"])
        return {**seen, "test": [*seen["test"], "z-1.jar"]} if broken else seen

    names = ("predict", "workspace", "observe", "harness")
    originals = {name: getattr(corpus, name) for name in names}
    # label, fixture, whether Maven and the harness have the jar and so
    # differ from the model, and the mismatches of the expectation
    for label, item, broken, expected in (
            ("control", fixture, False, 0),
            ("a wrong expectation", wrong, False, 1),
            ("an expectation that only the observations contradict", fixture, True, 1),
            ("an expectation that the model alone contradicts", wrong, True, 1)):
        corpus.predict = lambda worlds, *_: [prediction] * len(worlds)
        corpus.workspace = lambda *_: None
        corpus.observe = lambda base, home, mode, *_: [observed(version_of[home], mode, broken)]
        corpus.harness = lambda base, home, version, modes, *_: {
            (mode, 0): observed(corpus.without_maven(version), mode, broken) for mode in modes}
        try:
            results, standalone = corpus.check([item], "default", None)
        finally:
            for name, original in originals.items():
                setattr(corpus, name, original)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            failed = corpus.report([item], "default", results, standalone)
        count = {source: results.count(source) for source in ("maven", "harness", "expectation")}
        if (count["expectation"]["mismatched"] != expected or failed != bool(expected)
                or any(count[s]["mismatched"] != (count[s].total() - count[s]["excluded"] if broken else 0) for s in ("maven", "harness"))):
            raise RuntimeError(f"Harness and {label} in {fixture['name']}: {output.getvalue()}")
        if expected:
            print(f"Harness reports {label} in {fixture['name']}")


def check_harness_faults():
    fixtures = {f["name"]: f for f in corpus.load()}
    version, mode = "3.9.16", "bf/true"
    with tempfile.TemporaryDirectory() as work:
        names = sorted({"range-answer-race", "nearest-older-version-wins"} | {name for _, name, *_ in HARNESS_FAULTS})
        predictions = dict(zip(names, corpus.predict([corpus.world(fixtures[n]) for n in names], "tlc", work)))
    for label, name, control, faulty in HARNESS_FAULTS:
        model = corpus.normalize(predictions[name][version, mode, "late"])
        found = [corpus.differences(model, corpus.read(log, 1, [0])[0]) for log in (control, faulty)]
        if found[0] or not found[1]:
            raise RuntimeError(f"Harness and {label}: control {found[0]}, fault {found[1]}")
        print(f"Harness reports {label} in {name}")
    check_timing_faults(predictions["range-answer-race"])
    check_expectation_faults(fixtures["nearest-older-version-wins"], predictions["nearest-older-version-wins"])
    check_isolation()
    for label, worlds, only in (("an unknown name", [{"name": "a"}], "a,no-such-world"), ("an empty selection", [], None)):
        try:
            corpus.select(worlds, only)
        except SystemExit:
            print(f"Harness reports {label}")
        else:
            raise RuntimeError(f"Harness and {label}: accepted")
    if corpus.shortfall(2, 2) or not corpus.shortfall(1, 2):
        raise RuntimeError("Harness and a missing comparison: accepted")
    print("Harness reports a missing comparison")


if __name__ == "__main__":
    check_stages()
    check_fault("dropped child", "Keep(i) == Selected(n, ds[i])",
                r'Keep(i) == Selected(n, ds[i]) /\ ds[i].ga # "k"')
    check_fault("reversed root order", "queue = Children(Root)",
                "queue = <<Children(Root)[2], Children(Root)[1]>>")
    check_fault("provided treated as a leaf", 'IF n.dscope = "system"',
                'IF n.dscope = "provided"', graph="ProvidedFile")
    check_resolver_faults()
    check_harness_faults()
