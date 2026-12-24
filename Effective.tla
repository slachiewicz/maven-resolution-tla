------------------------------ MODULE Effective ------------------------------
(***************************************************************************)
(* The part of maven-model-builder that decides which declarations reach   *)
(* the Resolver: DefaultModelBuilder with profile selection and injection, *)
(* inheritance, interpolation, import of managed dependencies, injection   *)
(* of management and defaults, and validation. It does not depend on       *)
(* Resolver.tla.                                                           *)
(*                                                                         *)
(* A raw POM is a record                                                   *)
(*   g, a, ver : own coordinates, "" if inherited                          *)
(*   parent    : a sequence with at most one [g, a, ver]                   *)
(*   props     : [name -> value]                                           *)
(*   deps, managed : dependencies as in Resolver.tla, with raw strings     *)
(*   moved     : as in Resolver.tla                                        *)
(*   profiles  : a sequence of [id, default, property, deps, managed,      *)
(*               props]. property is a sequence with at most one           *)
(*               [name, value], which may start with "!"                   *)
(* The world holds app (the project), poms (the repository), modules (POMs *)
(* of the same reactor), order (their ids as the aggregator lists them),   *)
(* user (properties from -D), and on and off (profile ids from -P).        *)
(* A session has resolver 1 for Maven 3.9.16 and 2 for Maven 3.10.3.       *)
(*                                                                         *)
(* kind says for whom a model is built, because it changes what -D and -P  *)
(* can do:                                                                 *)
(*   "project"    the build's own POM and its parents                      *)
(*   "import"     a BOM that a project imports                             *)
(*   "descriptor" a POM that the Resolver reads, with its parents and BOMs *)
(***************************************************************************)
LOCAL INSTANCE Naturals
LOCAL INSTANCE Sequences
LOCAL INSTANCE FiniteSets

LOCAL Id(x) == x.g \o ":" \o x.a \o ":" \o x.ver
LOCAL Set(s) == {s[i] : i \in DOMAIN s}
LOCAL Over(low, high) == [k \in DOMAIN low \cup DOMAIN high |-> IF k \in DOMAIN high THEN high[k] ELSE low[k]]

\* Dependency.getManagementKey: the raw type and classifier. It differs from
\* the Resolver's key, where test-jar means jar with classifier tests.
ManagementKey(d) == <<d.g, d.a, IF d.type = "" THEN "jar" ELSE d.type, d.cls>>

-----------------------------------------------------------------------------
(* Merging lists: ModelMerger.MergingList and DefaultModelNormalizer *)

LOCAL At(list, d) == {i \in DOMAIN list : ManagementKey(list[i]) = ManagementKey(d)}

\* Adds src to a list with unique keys. An existing entry keeps its place and
\* is replaced only if src is dominant.
RECURSIVE AddAll(_, _, _)
AddAll(list, src, dominant) ==
    IF src = <<>> THEN list
    ELSE LET d == Head(src) old == At(list, d)
         IN AddAll(IF old = {} THEN Append(list, d)
                   ELSE IF dominant THEN [i \in DOMAIN list |-> IF i \in old THEN d ELSE list[i]] ELSE list,
                   Tail(src), dominant)

\* Of duplicates the last one wins at the place of the first one.
Unique(list) == AddAll(<<>>, list, TRUE)
\* An empty source leaves the target alone, even with duplicates.
MergeLists(target, src, dominant) == IF src = <<>> THEN target ELSE AddAll(Unique(target), src, dominant)

-----------------------------------------------------------------------------
(* Profiles: DefaultProfileSelector and PropertyProfileActivator *)

LOCAL StartsWith(s, p) == Len(s) >= Len(p) /\ SubSeq(s, 1, Len(p)) = p
LOCAL Rest(s, n) == SubSeq(s, n + 1, Len(s))

\* MavenCli.populateProperties also copies -D values to the system properties,
\* so they activate profiles of every kind of model. -P reaches the project
\* and its parents only.
ByProperty(w, p) ==
    /\ p.property # <<>>
    /\ LET name  == p.property[1].name
           value == p.property[1].value
           plain == IF StartsWith(name, "!") THEN Rest(name, 1) ELSE name
           given == IF plain \in DOMAIN w.user THEN w.user[plain] ELSE ""
       IN IF value # ""
          THEN IF StartsWith(value, "!") THEN Rest(value, 1) # given ELSE value = given
          ELSE (given # "") # StartsWith(name, "!")

\* Profiles that are active by default count only if no other profile of the
\* same POM is active.
ActiveProfiles(w, pom, kind) ==
    LET on  == IF kind = "project" THEN Set(w.on) ELSE {}
        off == IF kind = "project" THEN Set(w.off) ELSE {}
        chosen(p)  == p.id \notin off /\ (p.id \in on \/ ByProperty(w, p))
        picked     == SelectSeq(pom.profiles, chosen)
    IN IF picked # <<>> THEN picked ELSE SelectSeq(pom.profiles, LAMBDA p : p.default /\ p.id \notin off)

RECURSIVE Inject(_, _)
Inject(m, profiles) ==
    IF profiles = <<>> THEN m
    ELSE LET p == Head(profiles)
         IN Inject([m EXCEPT !.deps = MergeLists(@, p.deps, TRUE), !.managed = MergeLists(@, p.managed, TRUE),
                             !.props = Over(@, p.props)], Tail(profiles))

-----------------------------------------------------------------------------
(* Inheritance: DefaultModelBuilder.build and DefaultInheritanceAssembler. *)
(* The parent's entries follow the child's.                                *)

LOCAL Known(w, id) == id \in DOMAIN w.modules \/ id \in DOMAIN w.poms
LOCAL Lookup(w, id) == IF id \in DOMAIN w.modules THEN w.modules[id] ELSE w.poms[id]

\* validate20RawDependencies. The strict level is 3.0 in Maven 3.9.16 and 3.1
\* in 3.10.3, where a duplicate declaration became an error. That holds for
\* POMs of the build. readParentExternally lowers the level to 2.0 for parents
\* from a repository, and other POMs are read at the minimal level.
Repeated(list) == \E i, j \in DOMAIN list : i # j /\ ManagementKey(list[i]) = ManagementKey(list[j])
Rejected(session, w, pom, kind) ==
    /\ kind = "project" /\ session.resolver = 2
    /\ pom = w.app \/ \E id \in DOMAIN w.modules : w.modules[id] = pom
    /\ \/ Repeated(pom.deps) \/ Repeated(pom.managed)
       \/ \E p \in Set(pom.profiles) : Repeated(p.deps) \/ Repeated(p.managed)

RECURSIVE Assemble(_, _, _, _)
Assemble(session, w, pom, kind) ==
    LET raw  == IF Rejected(session, w, pom, kind) THEN {"duplicate"} ELSE {}
        own  == Inject([g |-> pom.g, a |-> pom.a, ver |-> pom.ver, parent |-> pom.parent, props |-> pom.props,
                        deps |-> Unique(pom.deps), managed |-> pom.managed, moved |-> pom.moved, errors |-> raw],
                       ActiveProfiles(w, pom, kind))
        up   == Assemble(session, w, Lookup(w, Id(pom.parent[1])), kind)
    IN IF pom.parent = <<>> THEN own
       ELSE IF ~Known(w, Id(pom.parent[1])) THEN [own EXCEPT !.errors = @ \cup {"parent"}]
       ELSE [own EXCEPT !.g = IF @ = "" THEN up.g ELSE @, !.ver = IF @ = "" THEN up.ver ELSE @,
                        !.props = Over(up.props, @), !.errors = @ \cup up.errors,
                        !.deps = MergeLists(@, up.deps, FALSE), !.managed = MergeLists(@, up.managed, FALSE)]

-----------------------------------------------------------------------------
(* Interpolation: AbstractStringBasedModelInterpolator.createValueSources. *)
(* Cyclic expressions and environment variables are out of bounds.         *)

\* Maven 3.10.3 lets only these names through to a POM from the repository.
LOCAL Safe(name) == name \in {"revision", "changelist", "sha1"} \/ StartsWith(name, "java.")
                    \/ StartsWith(name, "os.") \/ StartsWith(name, "maven.")

\* The value of an expression as a sequence of zero or one string.
Value(session, w, m, kind, name) ==
    LET own(field) == CASE field = "version" -> <<m.ver>>
                        [] field = "groupId" -> <<m.g>>
                        [] field = "artifactId" -> <<m.a>>
                        [] field = "parent.version" /\ m.parent # <<>> -> <<m.parent[1].ver>>
                        [] OTHER -> <<>>
        bare    == IF StartsWith(name, "project.") THEN Rest(name, 8)
                   ELSE IF StartsWith(name, "pom.") THEN Rest(name, 4) ELSE ""
        visible == name \in DOMAIN w.user /\ (kind = "project" \/ session.resolver = 1 \/ Safe(name))
    IN IF bare # "" /\ own(bare) # <<>> THEN own(bare)
       \* User properties come before those of the model. A descriptor gets
       \* them as system properties, which come after.
       ELSE IF visible /\ kind # "descriptor" THEN <<w.user[name]>>
       ELSE IF name \in DOMAIN m.props THEN <<m.props[name]>>
       ELSE IF visible THEN <<w.user[name]>>
       ELSE own(name)

LOCAL Find(s, p, from) ==
    LET hits == {i \in from..(Len(s) - Len(p) + 1) : SubSeq(s, i, i + Len(p) - 1) = p}
    IN IF hits = {} THEN 0 ELSE CHOOSE i \in hits : \A j \in hits : i <= j

RECURSIVE Expand(_, _, _, _, _)
Expand(session, w, m, kind, s) ==
    LET open  == Find(s, "${", 1)
        close == IF open = 0 THEN 0 ELSE Find(s, "}", open)
        name  == SubSeq(s, open + 2, close - 1)
        value == Value(session, w, m, kind, name)
    IN IF close = 0 THEN s
       ELSE SubSeq(s, 1, open - 1)
            \o (IF value = <<>> THEN SubSeq(s, open, close) ELSE Expand(session, w, m, kind, value[1]))
            \o Expand(session, w, m, kind, Rest(s, close))

LOCAL ExpandAll(session, w, m, kind, list) ==
    LET e(s) == Expand(session, w, m, kind, s)
    IN [i \in DOMAIN list |-> [list[i] EXCEPT !.g = e(@), !.a = e(@), !.ver = e(@), !.type = e(@), !.cls = e(@),
                                              !.scope = e(@)]]

Interpolate(session, w, m, kind) ==
    LET e(s) == Expand(session, w, m, kind, s)
        \* The own version may use properties, and project.version follows it.
        n    == [m EXCEPT !.ver = e(@), !.g = e(@)]
    IN [n EXCEPT !.deps = ExpandAll(session, w, n, kind, @), !.managed = ExpandAll(session, w, n, kind, @),
                 !.moved = [i \in DOMAIN @ |-> [@[i] EXCEPT !.g = Expand(session, w, n, kind, @),
                                                            !.a = Expand(session, w, n, kind, @),
                                                            !.ver = Expand(session, w, n, kind, @)]]]

-----------------------------------------------------------------------------
(* Management: importDependencyManagement, DefaultDependencyManagement-    *)
(* Importer and -Injector, and injectDefaultValues.                        *)

\* readParentExternally throws for a missing parent, which ends the first phase
\* of DefaultModelBuilder.build. Imports and the validation of the effective
\* model belong to the second phase and add nothing. The errors of raw models
\* that were read before stay.
LOCAL Stopped(m) == "parent" \in m.errors

\* The POM behind an import. DefaultProjectBuilder.populateReactorModelPool has
\* only the modules that passed the first phase. For the others the published
\* POM is used, which the harness writes without content if poms has none.
LOCAL Pooled(session, w, id) ==
    IF id \notin DOMAIN w.modules \/ ~Stopped(Assemble(session, w, w.modules[id], "project")) THEN Lookup(w, id)
    ELSE IF id \in DOMAIN w.poms THEN w.poms[id]
    ELSE [w.modules[id] EXCEPT !.parent = <<>>, !.props = <<>>, !.deps = <<>>, !.managed = <<>>, !.moved = <<>>,
                               !.profiles = <<>>]

LOCAL IsImport(d) == d.type = "pom" /\ d.scope = "import"

\* The BOMs that the projects of the build import, directly or through others.
\* importDependencyManagement keeps the management of a BOM in the cache of the
\* session. In 3.9.16 all builds use the tag ModelCacheTag.IMPORT, and projects
\* are built first, so descriptors get what was built for a project. In 3.10.3
\* projects use IMPORT_WITH_LOCATIONS and descriptors build their own. alone
\* means a Resolver without Maven, where no project is ever built.
RECURSIVE Reached(_, _, _, _)
Reached(session, w, ids, seen) ==
    LET new == {id \in ids \ seen : Known(w, id)}
        bom(id) == Interpolate(session, w, Assemble(session, w, Lookup(w, id), "import"), "import")
    IN IF new = {} THEN seen
       ELSE Reached(session, w, UNION {{Id(d) : d \in {x \in Set(bom(id).managed) : IsImport(x)}} : id \in new}, seen \cup new)

LOCAL Cached(session, w) ==
    LET project(pom) == Interpolate(session, w, Assemble(session, w, pom, "project"), "project")
        poms == {w.app} \cup {w.modules[id] : id \in DOMAIN w.modules}
    IN IF session.resolver = 2 \/ session.alone THEN {}
       ELSE Reached(session, w, UNION {{Id(d) : d \in {x \in Set(project(p).managed) : IsImport(x)}} : p \in poms}, {})

\* mergeDependency with the managed entry as recessive source. optional is not
\* injected, and exclusions only if the dependency has none.
RECURSIVE Fill(_, _)
Fill(d, managed) ==
    IF managed = <<>> THEN d
    ELSE LET x == Head(managed)
         IN Fill(IF ManagementKey(x) # ManagementKey(d) THEN d
                 ELSE [d EXCEPT !.ver = IF @ = "" THEN x.ver ELSE @, !.scope = IF @ = "" THEN x.scope ELSE @,
                                !.path = IF @ = "" THEN x.path ELSE @, !.excl = IF @ = <<>> THEN x.excl ELSE @],
                 Tail(managed))

LOCAL Complete(deps, managed) ==
    [i \in DOMAIN deps |-> LET d == Fill(deps[i], managed) IN [d EXCEPT !.scope = IF @ = "" THEN "compile" ELSE @]]

\* DefaultModelValidator.validateEffectiveModel. A project must have resolved
\* versions, a descriptor or a BOM is checked at the minimal level.
BadPath(d) == (d.scope = "system") # (d.path # "")
Invalid(d, kind) ==
    \/ d.ver = ""
    \/ BadPath(d)
    \/ kind = "project" /\ Find(d.ver, "${", 1) # 0
LOCAL Faults(deps, managed, kind) == {d \in Set(deps) : Invalid(d, kind)} \cup {d \in Set(managed) : BadPath(d)}

\* Managed dependencies after imports, and errors. The POM's own entries win
\* over imported ones, and an earlier import wins over a later one. A BOM goes
\* through both phases like any other model. If it is invalid, its errors go
\* to the importer and its management is not used.
RECURSIVE Imported(_, _, _, _, _), Collect(_, _, _, _, _)
Imported(session, w, m, kind, chain) ==
    LET boms == SelectSeq(m.managed, IsImport)
        own  == SelectSeq(m.managed, LAMBDA d : ~IsImport(d))
        got  == Collect(session, w, boms, kind, chain \cup {Id(m)})
    IN [managed |-> IF got.lists = 0 THEN own ELSE AddAll(Unique(own), got.managed, FALSE), errors |-> got.errors]

Collect(session, w, boms, kind, chain) ==
    IF boms = <<>> THEN [managed |-> <<>>, errors |-> {}, lists |-> 0]
    ELSE LET id     == Id(Head(boms))
             inner  == IF kind = "descriptor" /\ id \notin Cached(session, w) THEN "descriptor" ELSE "import"
             bom    == Interpolate(session, w, Assemble(session, w, Pooled(session, w, id), inner), inner)
             one    == IF id \in chain THEN [managed |-> <<>>, errors |-> {"import-cycle"}]
                       ELSE IF ~Known(w, id) THEN [managed |-> <<>>, errors |-> {"import"}]
                       ELSE IF Stopped(bom) THEN [managed |-> <<>>, errors |-> bom.errors]
                       ELSE LET r      == Imported(session, w, bom, inner, chain)
                                wrong  == Faults(Complete(bom.deps, r.managed), r.managed, inner)
                                errors == r.errors \cup bom.errors \cup (IF wrong = {} THEN {} ELSE {"invalid"})
                            IN [managed |-> IF errors = {} THEN r.managed ELSE <<>>, errors |-> errors]
             others == Collect(session, w, Tail(boms), kind, chain)
         IN [managed |-> one.managed \o others.managed, errors |-> one.errors \cup others.errors,
             lists |-> others.lists + (IF one.errors = {} THEN 1 ELSE 0)]

\* The effective model. errors is empty, or names what went wrong.
Effective(session, w, pom, kind) ==
    LET m    == Interpolate(session, w, Assemble(session, w, pom, kind), kind)
        got  == Imported(session, w, m, kind, {})
        full == Complete(m.deps, got.managed)
        bad  == Faults(full, got.managed, kind)
    IN [deps |-> full, managed |-> got.managed, moved |-> m.moved, ver |-> m.ver,
        errors |-> IF Stopped(m) THEN m.errors
                   ELSE m.errors \cup got.errors \cup (IF bad = {} THEN {} ELSE {"invalid"})]

-----------------------------------------------------------------------------
(* The other modules: DefaultProjectBuilder.build                          *)

\* The reactor modules that are read as parents of a POM.
RECURSIVE Ancestors(_, _)
Ancestors(w, pom) ==
    IF pom.parent = <<>> \/ ~Known(w, Id(pom.parent[1])) THEN {}
    ELSE LET id == Id(pom.parent[1])
         IN ({id} \cap DOMAIN w.modules) \cup Ancestors(w, Lookup(w, id))

\* The errors of the modules as pairs of cause and module. Both phases go on
\* with the next module after an error, and one error fails the build. The
\* models are read in the order of w.order, after the project. readParent keeps
\* the raw model of a parent in the cache, so only its first reader gets the
\* problems of validateRawModel. The module's own POM is always read again.
ModuleErrors(session, w) ==
    LET pom(n)  == w.modules[w.order[n]]
        read(n) == Ancestors(w, w.app) \cup UNION {Ancestors(w, pom(i)) : i \in 1..(n - 1)}
        repeats(n) == \E id \in {w.order[n]} \cup (Ancestors(w, pom(n)) \ read(n)) :
                          Rejected(session, w, w.modules[id], "project")
        found(n) == LET e == Effective(session, w, pom(n), "project").errors
                    IN IF repeats(n) THEN e ELSE e \ {"duplicate"}
    IN UNION {{<<cause, w.order[n]>> : cause \in found(n)} : n \in DOMAIN w.order}
=============================================================================
