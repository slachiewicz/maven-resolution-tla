------------------------------ MODULE Resolver ------------------------------
(***************************************************************************)
(* Functional model of one project resolution: collection into a dirty     *)
(* tree, conflict id ordering, conflict resolution and classpaths.         *)
(*                                                                         *)
(* MavenResolution.tla states the breadth-first rules for acyclic and      *)
(* small cyclic worlds. This module follows the Resolver classes named at  *)
(* each operator, so it also covers the cases where the order in which     *)
(* conflict groups are processed is visible. MC_pipeline checks that both  *)
(* agree where their domains overlap.                                      *)
(*                                                                         *)
(* A world is a record                                                     *)
(*   direct, managed : sequences of dependencies of the project            *)
(*   poms      : [id -> [deps, managed, moved, broken]] with               *)
(*               id = "group:artifact:ver". broken: cannot be read.        *)
(*               moved is a sequence with at most one relocation [g, a,    *)
(*               ver], where "" keeps the value                            *)
(*   files     : the system paths that exist                               *)
(*   available : [group:artifact -> versions in the repository metadata]   *)
(*   items     : [version -> items], see Versions.tla                      *)
(*   ranges    : [version -> ranges] for versions that are constraints     *)
(* A dependency is [g, a, type, cls, ver, scope, optional, excl, path].    *)
(* "" is unset. excl is a sequence of [g, a] patterns, "*" matches all.    *)
(* A session is [resolver |-> 1 (1.9.27) or 2 (2.0.27),                    *)
(*   collector |-> "bf" or "df", skipper |-> "ga", "gav" or "none",        *)
(*   manager |-> "classic" or "transitive",                                *)
(*   timing |-> "early", "late" or "last", see Ask].                       *)
(***************************************************************************)
LOCAL INSTANCE Integers
LOCAL INSTANCE Sequences
LOCAL INSTANCE FiniteSets
LOCAL INSTANCE Versions

Elems(s) == {s[i] : i \in DOMAIN s}
Front(p) == SubSeq(p, 1, Len(p) - 1)
MinOf(S) == CHOOSE m \in S : \A n \in S : m <= n
PosOf(s, x) == CHOOSE i \in DOMAIN s : s[i] = x
Put(f, k, v) == [x \in DOMAIN f \cup {k} |-> IF x = k THEN v ELSE f[x]]
Or(x, default) == IF x = "" THEN default ELSE x

-----------------------------------------------------------------------------
(* Identity: DefaultArtifactHandlerManager and the handlers of maven-core. *)

Handler(type) ==
    LET java(ext, cls) == [ext |-> ext, cls |-> cls, onPath |-> TRUE, fat |-> FALSE]
        fat(ext)       == [ext |-> ext, cls |-> "", onPath |-> FALSE, fat |-> TRUE]
    IN CASE type \in {"jar", "ejb", "maven-plugin"} -> java("jar", "")
         [] type = "ejb-client"  -> java("jar", "client")
         [] type = "test-jar"    -> java("jar", "tests")
         [] type = "javadoc"     -> java("jar", "javadoc")
         [] type = "java-source" -> [java("jar", "sources") EXCEPT !.onPath = FALSE]
         [] type \in {"war", "ear", "rar"} -> fat(type)
         [] OTHER -> [ext |-> type, cls |-> "", onPath |-> FALSE, fat |-> FALSE]

\* A dependency with defaults filled in. Its version is not part of the key.
Normal(d) ==
    LET type == Or(d.type, "jar")
    IN [g |-> d.g, a |-> d.a, type |-> type, cls |-> Or(d.cls, Handler(type).cls), ver |-> d.ver,
        scope |-> Or(d.scope, "compile"), optional |-> d.optional, excl |-> Elems(d.excl), path |-> d.path]
Key(d) == <<d.g, d.a, Handler(d.type).ext, d.cls>>
PomId(d) == d.g \o ":" \o d.a \o ":" \o d.ver
\* AbstractArtifact.toString, without and with the version.
Name(d) == d.g \o ":" \o d.a \o ":" \o Handler(d.type).ext \o (IF d.cls = "" THEN "" ELSE ":" \o d.cls)
Label(d) == Name(d) \o ":" \o d.ver
\* The properties of an artifact take part in its equality.
Art(d) == <<Key(d), d.ver, d.path, d.type>>

-----------------------------------------------------------------------------
(* Management and selection: ClassicDependencyManager,                     *)
(* TransitiveDependencyManager, and the scope, optional and exclusion      *)
(* selectors of MavenRepositorySystemUtils.                                *)

\* A manager is [depth, layers]. depth counts derivations, 1 for the direct
\* dependencies. A layer maps keys to rules, [ver, scope, path, optional,
\* excl]. The classic manager has the project's rules as its only layer. The
\* transitive one of 2.0.27 has one layer per POM on the path, from the root,
\* and a layer holds only keys that no earlier layer has. In 1.9.27 all rules
\* are merged into one layer.
\* In 1.9.27 excl maps to the owner of a set in st.sets, because a derived
\* manager shares the sets of its parent, and additions reach all owners.
\* Elsewhere excl holds the set itself.
Shares(session) == session.manager = "transitive" /\ session.resolver = 1

\* The first entry that sets a property wins.
ManagedValue(managed, key, field) ==
    LET hits == {i \in DOMAIN managed : Key(Normal(managed[i])) = key /\ managed[i][field] # ""}
    IN IF hits = {} THEN "" ELSE managed[MinOf(hits)][field]

\* Exclusions of all matching entries accumulate.
ManagedExclusions(managed, key) ==
    UNION {Elems(managed[i].excl) : i \in {j \in DOMAIN managed : Key(Normal(managed[j])) = key}}

KeysWith(managed, Has(_)) == {Key(Normal(managed[i])) : i \in {j \in DOMAIN managed : Has(managed[j])}}
LayerOf(managed) ==
    LET rules(field) == [k \in KeysWith(managed, LAMBDA d : d[field] # "") |-> ManagedValue(managed, k, field)]
    IN [ver |-> rules("ver"), scope |-> rules("scope"), path |-> rules("path"),
        optional |-> KeysWith(managed, LAMBDA d : d.optional),
        excl |-> [k \in KeysWith(managed, LAMBDA d : d.excl # <<>>) |-> ManagedExclusions(managed, k)]]

Without(f, known) == [k \in DOMAIN f \ known |-> f[k]]
Over(f, g) == [k \in DOMAIN f \cup DOMAIN g |-> IF k \in DOMAIN f THEN f[k] ELSE g[k]]
Known(mgr, field) == UNION {DOMAIN mgr.layers[i][field] : i \in DOMAIN mgr.layers}
Empty(layer) == layer.optional = {} /\ \A f \in {"ver", "scope", "path", "excl"} : DOMAIN layer[f] = {}

\* deriveChildManager, for the POM at the end of path with these rules.
\* Returns the manager and the exclusion sets of 1.9.27.
Derive(session, mgr, managed, path, sets) ==
    LET new   == LayerOf(managed)
        down  == mgr.depth + 1
        same  == [mgr |-> mgr, sets |-> sets]
    IN IF session.manager = "classic" THEN [same EXCEPT !.mgr.depth = 2]
       ELSE IF Shares(session)
       THEN LET old    == mgr.layers[1]
                fresh  == DOMAIN new.excl \ DOMAIN old.excl
                owner(k) == IF k \in fresh THEN <<path, k>> ELSE old.excl[k]
                added  == {owner(k) : k \in DOMAIN new.excl}
                gain(o) == UNION {new.excl[k] : k \in {x \in DOMAIN new.excl : owner(x) = o}}
            IN [mgr |-> [depth |-> down,
                         layers |-> <<[ver |-> Over(old.ver, new.ver), scope |-> Over(old.scope, new.scope),
                                       path |-> Over(old.path, new.path), optional |-> old.optional \cup new.optional,
                                       excl |-> [k \in DOMAIN old.excl \cup fresh |-> owner(k)]]>>],
                sets |-> [o \in DOMAIN sets \cup added |->
                             (IF o \in DOMAIN sets THEN sets[o] ELSE {}) \cup (IF o \in added THEN gain(o) ELSE {})]]
       \* isInheritedDerived: scope and optional come from the root only.
       ELSE LET layer == [ver |-> Without(new.ver, Known(mgr, "ver")), scope |-> [x \in {} |-> ""], optional |-> {},
                          path |-> Without(new.path, Known(mgr, "path")), excl |-> new.excl]
            IN IF mgr.depth >= 2 /\ Empty(layer) /\ Empty(mgr.layers[mgr.depth]) THEN same
               ELSE [mgr |-> [depth |-> down, layers |-> Append(mgr.layers, layer)], sets |-> sets]

\* The manager of the direct dependencies.
RootManager(session, w) ==
    LET layer == LayerOf(w.managed)
        owned == [k \in DOMAIN layer.excl |-> <<<<>>, k>>]
    IN IF Shares(session)
       THEN [mgr |-> [depth |-> 1, layers |-> <<[layer EXCEPT !.excl = owned]>>],
             sets |-> [o \in {owned[k] : k \in DOMAIN owned} |-> layer.excl[o[2]]]]
       ELSE [mgr |-> [depth |-> 1, layers |-> <<layer>>], sets |-> [x \in {} |-> {}]]

Content(session, mgr, sets) ==
    IF Shares(session) THEN [k \in DOMAIN mgr.layers[1].excl |-> sets[mgr.layers[1].excl[k]]] ELSE <<>>
\* What equals of the managers compares. It leaves local paths out. From depth
\* two on all classic managers are equal.
ManagerId(session, mgr, sets) ==
    IF session.manager = "classic" THEN <<>>
    ELSE <<mgr.depth, Content(session, mgr, sets),
           [i \in DOMAIN mgr.layers |-> <<mgr.layers[i].ver, mgr.layers[i].scope, mgr.layers[i].optional,
                                          IF Shares(session) THEN <<>> ELSE mgr.layers[i].excl>>]>>

\* The rule for this key in the layers up to the last one that counts.
\* LayeredMap.get starts with the newest layer. That the outermost rule wins
\* is due to Derive, which records a key only once.
Rule(mgr, field, key, last) ==
    LET hits == {i \in 1..last : key \in DOMAIN mgr.layers[i][field]}
    IN IF hits = {} THEN "" ELSE mgr.layers[CHOOSE i \in hits : \A j \in hits : j <= i][field][key]
RuledExclusions(session, mgr, sets, key) ==
    UNION {IF Shares(session) THEN sets[mgr.layers[i].excl[key]] ELSE mgr.layers[i].excl[key] :
              i \in {n \in DOMAIN mgr.layers : key \in DOMAIN mgr.layers[n].excl}}

\* manageDependency and PremanagedDependency.create. A managed scope other than
\* system drops the local path, system scope takes the managed one. In 2.0.27
\* the rules of a POM for versions do not count for its own dependencies.
\* Exclusions count from depth one, everything else from depth two. keep
\* leaves the version.
Manage(session, mgr, sets, d, keep) ==
    LET key   == Key(d)
        far   == mgr.depth >= 2
        all   == Len(mgr.layers)
        above == IF session.manager = "transitive" /\ session.resolver = 2 THEN all - 1 ELSE all
        ver   == IF far /\ ~keep THEN Rule(mgr, "ver", key, above) ELSE ""
        scope == IF far THEN Rule(mgr, "scope", key, above) ELSE ""
        path  == IF far THEN Rule(mgr, "path", key, all) ELSE ""
        final == Or(scope, d.scope)
    IN [d |-> [d EXCEPT !.ver = Or(ver, @), !.scope = final,
                        !.optional = @ \/ (far /\ \E i \in 1..above : key \in mgr.layers[i].optional),
                        !.excl = @ \cup RuledExclusions(session, mgr, sets, key),
                        !.path = IF scope # "" /\ scope # "system" THEN ""
                                 ELSE IF final = "system" THEN Or(path, @) ELSE @],
        fixed |-> scope # ""]

Matches(x, d) == x.g \in {"*", d.g} /\ x.a \in {"*", d.a}

\* Selectors see the declaration before management.
Selects(ctx, d) ==
    /\ \A x \in ctx.excl : ~Matches(x, d)
    /\ Len(ctx.path) > 0 => ~d.optional /\ d.scope \notin {"test", "provided"}

-----------------------------------------------------------------------------
(* Descriptors: DefaultVersionRangeResolver and DefaultArtifactDescriptor- *)
(* Reader. The reader follows relocations and returns the target's POM.    *)

IsRange(w, ver) == ver \in DOMAIN w.ranges

RECURSIVE Ascend(_, _, _)
Ascend(session, w, S) ==
    IF S = {} THEN <<>>
    ELSE LET low == CHOOSE x \in S : \A y \in S : CompareVersions(session.resolver, w.items[x], w.items[y]) <= 0
         IN <<low>> \o Ascend(session, w, S \ {low})

\* Matching versions in ascending order. An exact range needs no metadata.
Candidates(session, w, d) ==
    IF ~IsRange(w, d.ver) THEN <<d.ver>>
    ELSE LET c  == w.ranges[d.ver]
             ga == d.g \o ":" \o d.a
         IN IF Len(c) = 1 /\ c[1].low # <<>> /\ c[1].low = c[1].high THEN <<c[1].text>>
            ELSE IF ga \notin DOMAIN w.available THEN <<>>
            ELSE Ascend(session, w, {v \in Elems(w.available[ga]) : Allows(session.resolver, c, w.items[v])})

NoPom == [deps |-> <<>>, managed |-> <<>>, moved |-> <<>>, broken |-> FALSE]
\* loadPom. Cyclic relocations are outside the bound. The result has the
\* final coordinates in d and the keys that were left behind in from.
RECURSIVE Follow(_, _, _)
Follow(w, d, from) ==
    LET pom   == IF PomId(d) \in DOMAIN w.poms THEN w.poms[PomId(d)] ELSE NoPom
        to    == pom.moved[1]
        there == [d EXCEPT !.g = Or(to.g, @), !.a = Or(to.a, @), !.ver = Or(to.ver, @)]
    IN IF pom.moved = <<>> \/ there = d
       THEN [d |-> d, from |-> from, deps |-> pom.deps, managed |-> pom.managed, broken |-> pom.broken]
       ELSE Follow(w, there, from \cup {Key(d)})

-----------------------------------------------------------------------------
(* Collection. A node of the graph: `at' is its path as node numbers,      *)
(* `list' the path of the node that owns its child list. Three cases share *)
(* a list: a cycle, where a key repeats on the path, uses the ancestor's   *)
(* children; a DataPool hit uses those of the first node with the same     *)
(* artifact, selector and manager; every other node owns its list.         *)

\* ctx: path and keys of the parents, the exclusions in force and the manager.
Enter(ctx, node, d, mgr) ==
    [path |-> node.at, keys |-> Append(ctx.keys, Key(d)), excl |-> ctx.excl \cup d.excl, mgr |-> mgr]

\* DataPool.toKey. From depth two on, the scope and optional selectors are
\* equal. The hash of a manager stays as it was when the key was made, while
\* equals looks at the sets as they are now. So both must agree for a hit.
PoolKey(session, ctx, d, mgr, sets) == <<Art(d), ctx.excl \cup d.excl, ManagerId(session, mgr, sets)>>
PoolHits(session, st, key, mgr, sets) ==
    IF key \notin DOMAIN st.pool THEN <<>>
    ELSE SelectSeq(st.pool[key], LAMBDA e : Content(session, e.mgr, sets) = Content(session, mgr, sets))
PoolAdd(pool, key, list, mgr) ==
    Put(pool, key, (IF key \in DOMAIN pool THEN pool[key] ELSE <<>>) \o <<[list |-> list, mgr |-> mgr]>>)
\* DefaultDependencyCycle.find ignores the version.
Repeats(ctx, d) == {k \in DOMAIN ctx.keys : ctx.keys[k] = Key(d)}

\* version is the one that was looked up. It differs from d.ver if a relocated
\* version closes a cycle, and it is the one that the version selector uses.
Node(ctx, st, m, d, version, range, from) ==
    LET own == Append(ctx.path, Len(st.nodes) + 1)
    IN [at |-> own, list |-> IF Repeats(ctx, d) = {} THEN own ELSE SubSeq(own, 1, MinOf(Repeats(ctx, d))),
        key |-> Key(d), keys |-> {Key(d)} \cup from, d |-> d, version |-> version,
        scope |-> m.d.scope, mscope |-> m.fixed, range |-> range]

\* Results.addException. Collection continues, and all failures are reported.
\* ArtifactDescriptorException names the requested artifact, not the target of
\* a relocation, and filterVersions names the one with the range.
Failed(st, why, d) == [st EXCEPT !.errors = @ \cup {<<why, Label(d)>>}]

\* DfDependencyCollector. from holds the keys that a relocation left behind.
\* versions is in ascending order. In 1.9.27 both collectors return after a
\* relocated version and ignore the remaining ones.
RECURSIVE Df(_, _, _, _, _), DfOne(_, _, _, _, _, _, _), DfVersions(_, _, _, _, _, _, _)
Df(session, w, ds, ctx, st) ==
    IF ds = <<>> THEN st
    ELSE Df(session, w, Tail(ds), ctx, DfOne(session, w, Normal(Head(ds)), ctx, {}, FALSE, st))

DfOne(session, w, raw, ctx, from, keep, st) ==
    LET m == Manage(session, ctx.mgr, st.sets, raw, keep)
        c == Candidates(session, w, m.d)
    IN IF ~Selects(ctx, raw) THEN st
       ELSE IF c = <<>> THEN Failed(st, "no-version", m.d)
       ELSE DfVersions(session, w, m, ctx, from, c, st)

DfVersions(session, w, m, ctx, from, versions, st) ==
    IF versions = <<>> THEN st
    ELSE LET asked == [m.d EXCEPT !.ver = Head(versions)]
             leaf  == m.d.path # ""
             found == IF leaf THEN [d |-> asked, from |-> {}, deps |-> <<>>, managed |-> <<>>, broken |-> FALSE] ELSE Follow(w, asked, {})
             d     == found.d
             range == IF IsRange(w, m.d.ver) THEN w.ranges[m.d.ver] ELSE <<>>
             node  == Node(ctx, st, m, d, asked.ver, range, from)
             deps  == IF Handler(d.type).fat THEN <<>> ELSE found.deps
             below == Derive(session, ctx.mgr, found.managed, node.at, st.sets)
             key   == PoolKey(session, ctx, d, below.mgr, below.sets)
             hits  == PoolHits(session, st, key, below.mgr, below.sets)
             next  ==
                IF found.broken THEN Failed([st EXCEPT !.nodes = Append(@, node)], "bad-descriptor", asked)
                ELSE IF Repeats(ctx, d) # {} THEN [st EXCEPT !.nodes = Append(@, node)]
                ELSE IF found.from # {}
                     THEN DfOne(session, w, d, ctx, found.from, d.g = asked.g /\ d.a = asked.a, st)
                ELSE IF deps = <<>> THEN [st EXCEPT !.nodes = Append(@, node)]
                ELSE IF hits # <<>> THEN [st EXCEPT !.nodes = Append(@, [node EXCEPT !.list = hits[1].list]), !.sets = below.sets]
                ELSE Df(session, w, deps, Enter(ctx, node, d, below.mgr),
                        [st EXCEPT !.nodes = Append(@, node), !.pool = PoolAdd(@, key, node.at, below.mgr), !.sets = below.sets])
         IN IF session.resolver = 1 /\ found.from # {} /\ Repeats(ctx, d) = {} THEN next
            ELSE DfVersions(session, w, m, ctx, from, Tail(versions), next)

\* BfDependencyCollector queues selected dependencies and asks for their
\* descriptors at once. ParallelDescriptorResolver keys the answer by id,
\* without local path and type, and processDependency replaces the artifact
\* with the one in the answer. So the first request for an id decides the
\* local path and type of all nodes with that id. A range with several
\* matches also answers for each of them, and that answer carries the range:
\* a plain dependency on such a version gets it as a hard constraint.
\* A worker thread stores these extra answers at some time between the request
\* for the range and the processing of its node. "early" and "late" are the
\* two ends. If two ranges answer for the same version, the first one to
\* finish wins. "last" is early, but the last requested range wins. Different
\* results for these three mean that Maven is not deterministic. They do not
\* cover every order of three or more overlapping ranges.
AskId(d, ver) == <<Key(d), ver>>
Answer(w, d) == [path |-> d.path, type |-> d.type, range |-> IF IsRange(w, d.ver) THEN w.ranges[d.ver] ELSE <<>>]
AddAnswers(w, asked, d, ids) ==
    [id \in DOMAIN asked \cup ids |-> IF id \in DOMAIN asked THEN asked[id] ELSE Answer(w, d)]
Spread(session, w, asked, d) ==
    LET c        == Candidates(session, w, d)
        ids      == {AskId(d, c[i]) : i \in DOMAIN c}
        \* Plain versions whose answer came from an earlier range.
        borrowed == IF session.timing # "last" THEN {}
                    ELSE {id \in ids \cap DOMAIN asked : asked[id].range # <<>>}
    IN IF Len(c) > 1 THEN AddAnswers(w, [id \in DOMAIN asked \ borrowed |-> asked[id]], d, ids) ELSE asked
Ask(session, w, asked, d) ==
    IF AskId(d, d.ver) \in DOMAIN asked THEN asked
    ELSE LET own == AddAnswers(w, asked, d, {AskId(d, d.ver)})
         IN IF session.timing = "late" THEN own ELSE Spread(session, w, own, d)

\* keep leaves the versions of the new entries alone. doRecurse gets it from the
\* relocation that led to their parent. df has no such parameter.
RECURSIVE Enqueue(_, _, _, _, _, _)
Enqueue(session, w, ds, ctx, keep, st) ==
    IF ds = <<>> THEN st
    ELSE LET raw == Normal(Head(ds))
             m   == Manage(session, ctx.mgr, st.sets, raw, keep)
         IN Enqueue(session, w, Tail(ds), ctx, keep,
                    IF ~Selects(ctx, raw) THEN st
                    ELSE [st EXCEPT !.queue = Append(@, [ctx |-> ctx, m |-> m]), !.asked = Ask(session, w, @, m.d)])

\* DefaultDependencyResolutionSkipper. level counts nodes per depth, at gives
\* the coordinate of a visited node, left the coordinate of the leftmost
\* expansion per artifact, won the cached artifacts, rivals the cached
\* versions that conflict with others, and forced the nodes that were
\* expanded again because they lie left of an earlier expansion.
\*   "ga"   1.9.27 true, 2.0.27 versionless: other versions and duplicates
\*   "gav"  2.0.27 versioned: duplicates only
\*   "none" false
\* 2.0.27 exempts nodes that come from a range from the version check.
NoSkips == [level |-> <<>>, at |-> [x \in {} |-> <<>>], left |-> [x \in {} |-> <<>>],
            won |-> {}, rivals |-> {}, forced |-> {}]

Skip(session, sk, node) ==
    LET depth  == Len(node.at)
        level  == [n \in 1..(IF depth > Len(sk.level) THEN depth ELSE Len(sk.level)) |->
                      (IF n <= Len(sk.level) THEN sk.level[n] ELSE 0) + (IF n = depth THEN 1 ELSE 0)]
        own    == <<depth, level[depth]>>
        art    == Art(node.d)
        exempt == session.resolver = 2 /\ node.range # <<>>
        rival  == /\ session.skipper = "ga"
                  /\ ~exempt
                  /\ \E x \in sk.rivals : x[1] = node.key /\ x[2] # node.d.ver
        double == art \in sk.won
        \* Left of the earlier expansion, judged by the ancestor on its level.
        leftOf == /\ art \in DOMAIN sk.left
                  /\ sk.left[art][1] < depth
                  /\ sk.at[SubSeq(node.at, 1, sk.left[art][1])][2] < sk.left[art][2]
        expand == ~rival /\ (double => leftOf)
        forced == IF ~rival /\ double /\ leftOf THEN sk.forced \cup {node.at} ELSE sk.forced
        clean  == \A n \in 1..depth : SubSeq(node.at, 1, n) \notin forced
        seen   == [sk EXCEPT !.level = level, !.at = Put(@, node.at, own), !.forced = forced]
    IN IF session.skipper = "none" THEN [expand |-> TRUE, sk |-> sk]
       ELSE [expand |-> expand,
             sk |-> IF ~expand THEN seen
                    ELSE [seen EXCEPT !.left = Put(@, art, own),
                                      !.won = IF clean THEN @ \cup {art} ELSE @,
                                      !.rivals = IF clean /\ ~exempt THEN @ \cup {<<node.key, node.d.ver>>} ELSE @]]

\* processDependency for one queue entry. versions is used from the end,
\* which gives descending order. fixed is disableVersionManagement. 2.0.27 asks
\* the pool with the manager of the parent first (speculativeKey), and derives
\* the own one only if that fails.
RECURSIVE BfVersions(_, _, _, _, _, _, _, _)
BfVersions(session, w, m, ctx, from, fixed, versions, st) ==
    IF versions = <<>> THEN st
    ELSE LET answer == st.asked[AskId(m.d, m.d.ver)]
             asked  == [m.d EXCEPT !.ver = versions[Len(versions)], !.path = answer.path, !.type = answer.type]
             found  == IF answer.path # "" THEN [d |-> asked, from |-> {}, deps |-> <<>>, managed |-> <<>>, broken |-> FALSE] ELSE Follow(w, asked, {})
             d      == found.d
             node   == Node(ctx, st, m, d, asked.ver, answer.range, from)
             deps   == IF m.d.path # "" \/ Handler(m.d.type).fat THEN <<>> ELSE found.deps
             early  == IF session.resolver = 1 THEN <<>>
                       ELSE PoolHits(session, st, PoolKey(session, ctx, d, ctx.mgr, st.sets), ctx.mgr, st.sets)
             below  == Derive(session, ctx.mgr, found.managed, node.at, st.sets)
             key    == PoolKey(session, ctx, d, below.mgr, below.sets)
             hits   == early \o PoolHits(session, st, key, below.mgr, below.sets)
             keep   == d.g = asked.g /\ d.a = asked.a
             again  == Manage(session, ctx.mgr, st.sets, d, keep)
             moves  == found.from # {} /\ Repeats(ctx, d) = {}
             skip   == Skip(session, st.sk, node)
             here   == [st EXCEPT !.nodes = Append(@, node)]
             next   ==
                IF found.broken THEN Failed(here, "bad-descriptor", asked)
                ELSE IF Repeats(ctx, d) # {} THEN here
                ELSE IF moves
                     THEN IF ~Selects(ctx, d) THEN st
                          ELSE LET c == Candidates(session, w, again.d)
                                   s == [st EXCEPT !.asked = LET a == Ask(session, w, @, again.d)
                                                         IN IF session.timing = "late" THEN Spread(session, w, a, again.d) ELSE a]
                               IN IF c = <<>> THEN Failed(s, "no-version", again.d)
                                  ELSE BfVersions(session, w, again, ctx, found.from, keep, c, s)
                ELSE IF deps = <<>> THEN [here EXCEPT !.sk = skip.sk]
                ELSE IF hits # <<>> THEN [st EXCEPT !.nodes = Append(@, [node EXCEPT !.list = hits[1].list]), !.sets = below.sets]
                ELSE IF skip.expand
                     THEN Enqueue(session, w, deps, Enter(ctx, node, d, below.mgr), fixed,
                                  [here EXCEPT !.sk = skip.sk, !.pool = PoolAdd(@, key, node.at, below.mgr), !.sets = below.sets])
                ELSE [here EXCEPT !.sk = skip.sk, !.sets = below.sets]
         IN IF moves /\ session.resolver = 1 THEN next
            ELSE BfVersions(session, w, m, ctx, from, fixed, Front(versions), next)

RECURSIVE Bf(_, _, _)
Bf(session, w, st) ==
    IF st.queue = <<>> THEN st
    ELSE LET q == Head(st.queue)
             c == Candidates(session, w, q.m.d)
             s == [st EXCEPT !.queue = Tail(@), !.asked = IF session.timing = "late" THEN Spread(session, w, @, q.m.d) ELSE @]
         IN Bf(session, w, IF c = <<>> THEN Failed(s, "no-version", q.m.d)
                           ELSE BfVersions(session, w, q.m, q.ctx, {}, FALSE, c, s))

Collected(session, w) ==
    LET root == RootManager(session, w)
        top  == [path |-> <<>>, keys |-> <<>>, excl |-> {}, mgr |-> root.mgr]
        none == [x \in {} |-> <<>>]
        st   == [nodes |-> <<>>, pool |-> none, errors |-> {}, queue |-> <<>>, asked |-> none, sk |-> NoSkips,
                 sets |-> root.sets]
    IN IF session.collector = "df" THEN Df(session, w, w.direct, top, st)
       ELSE Bf(session, w, Enqueue(session, w, w.direct, top, FALSE, st))

\* Node numbers in a child list, in the order in which they were added.
ListOf(nodes, owner) == SelectSeq([n \in DOMAIN nodes |-> n], LAMBDA n : Front(nodes[n].at) = owner)

\* The graph unfolded to a tree in preorder, cut where a list repeats.
RECURSIVE Unfold(_, _, _, _)
Unfold(nodes, kids, path, lists) ==
    IF kids = <<>> THEN <<>>
    ELSE LET n     == Head(kids)
             below == ListOf(nodes, nodes[n].list)
             cut   == nodes[n].list \in lists
             row   == [node |-> n, path |-> Append(path, n), loop |-> cut /\ below # <<>>]
         IN <<row>> \o (IF cut THEN <<>> ELSE Unfold(nodes, below, row.path, lists \cup {nodes[n].list}))
                    \o Unfold(nodes, Tail(kids), path, lists)

Rows(nodes) == Unfold(nodes, ListOf(nodes, <<>>), <<>>, {<<>>})

-----------------------------------------------------------------------------
(* ConflictIdSorter *)

\* buildConflictIdDAG visits each node once. Edges are recorded in visiting
\* order as [from, to, depth], with row 0 for the root.
RECURSIVE Visit(_, _, _, _, _)
Visit(nodes, from, kids, depth, st) ==
    IF kids = <<>> THEN st
    ELSE LET kid  == Head(kids)
             seen == [st EXCEPT !.edges = Append(@, [from |-> from, to |-> kid, depth |-> depth])]
             deep == IF kid \in st.visited THEN seen
                     ELSE Visit(nodes, kid, ListOf(nodes, nodes[kid].list), depth + 1,
                                [seen EXCEPT !.visited = @ \cup {kid}])
         IN Visit(nodes, from, Tail(kids), depth, deep)

Edges(nodes) == Visit(nodes, 0, ListOf(nodes, <<>>), 1, [visited |-> {}, edges |-> <<>>]).edges

\* ConflictMarker.analyze visits the nodes in the same order. A relocated
\* node also carries its former keys, and nodes with a common key belong to
\* one conflict group. Merging makes a new group with a new number, so the
\* numbers need not follow the order of the visit.
\*   st.of maps a key to its group [keys, number], st.next is the counter.
RECURSIVE Join(_, _, _, _)
Join(st, keys, own, group) ==
    IF keys = <<>> THEN [st |-> st, group |-> group, fix |-> TRUE]
    ELSE LET k     == Head(keys)
             g     == IF k \in DOMAIN st.of THEN <<st.of[k]>> ELSE <<>>
             new(set) == Join([st EXCEPT !.next = @ + 1], Tail(keys), own, <<[keys |-> set, number |-> st.next]>>)
         IN IF g = <<>> \/ g = group THEN Join(st, Tail(keys), own, group)
            ELSE IF group = <<>>
                 THEN IF own \subseteq g[1].keys THEN [st |-> st, group |-> g, fix |-> FALSE]
                      ELSE new(g[1].keys \cup own)
            ELSE IF group[1].keys \subseteq g[1].keys THEN [st |-> st, group |-> g, fix |-> FALSE]
            ELSE IF g[1].keys \subseteq group[1].keys THEN Join(st, Tail(keys), own, group)
            ELSE new(g[1].keys \cup group[1].keys)

RECURSIVE Analyze(_, _, _)
Analyze(nodes, order, st) ==
    IF order = <<>> THEN st
    ELSE LET own   == nodes[Head(order)].keys
             list  == LET RECURSIVE Seq1(_)
                          Seq1(S) == IF S = {} THEN <<>> ELSE LET x == CHOOSE y \in S : TRUE IN <<x>> \o Seq1(S \ {x})
                      IN Seq1(own)
             r     == Join(st, list, own, <<>>)
             last  == IF r.group # <<>> THEN r ELSE
                      [st |-> [r.st EXCEPT !.next = @ + 1], group |-> <<[keys |-> own, number |-> r.st.next]>>, fix |-> TRUE]
             of    == IF ~last.fix THEN last.st.of
                      ELSE [k \in DOMAIN last.st.of \cup last.group[1].keys |->
                               IF k \in last.group[1].keys THEN last.group[1] ELSE last.st.of[k]]
         IN Analyze(nodes, Tail(order), [last.st EXCEPT !.of = of])

\* The group number replaces the key from here on.
Marked(nodes) ==
    LET edges == Edges(nodes)
        first == SelectSeq([i \in DOMAIN edges |-> i], LAMBDA i : \A j \in 1..(i - 1) : edges[j].to # edges[i].to)
        of    == Analyze(nodes, [i \in DOMAIN first |-> edges[first[i]].to], [of |-> [x \in {} |-> <<>>], next |-> 0]).of
    IN [n \in DOMAIN nodes |-> [nodes[n] EXCEPT !.key = of[nodes[n].key].number]]

\* Children of a conflict id come out of a HashSet with 16 buckets. 1.9.27
\* hashes the number, 2.0.27 its decimal string. Sets of more than twelve
\* children, and the order within a bucket, are outside the bound.
Bucket(session, number) ==
    IF session.resolver = 1 \/ number < 10 THEN number % 16
    ELSE (31 * (48 + (number \div 10)) + 48 + (number % 10)) % 16

\* Lowering a depth continues through the children that are known so far.
RECURSIVE Pullup(_, _, _, _)
Pullup(ids, depths, k, depth) ==
    IF depth >= depths[k] THEN depths
    ELSE LET RECURSIVE Each(_, _)
             Each(S, ds) == IF S = {} THEN ds
                            ELSE LET c == MinOf(S) IN Each(S \ {c}, Pullup(ids, ds, c, depth + 1))
         IN Each(ids.kids[k], [depths EXCEPT ![k] = depth])

\* Conflict ids are numbered in order of first visit.
RECURSIVE IdGraph(_, _, _, _)
IdGraph(nodes, edges, i, ids) ==
    IF i > Len(edges) THEN ids
    ELSE LET e     == edges[i]
             key   == nodes[e.to].key
             known == key \in Elems(ids.order)
             grown == IF known THEN ids
                      ELSE [order |-> Append(ids.order, key),
                            kids  |-> Append(ids.kids, {}),
                            depth |-> Append(ids.depth, e.depth)]
             to    == PosOf(grown.order, key)
             lower == IF known THEN [grown EXCEPT !.depth = Pullup(grown, grown.depth, to, e.depth)]
                      ELSE grown
             next  == IF e.from = 0 THEN lower
                      ELSE LET from == PosOf(lower.order, nodes[e.from].key)
                           IN [lower EXCEPT !.kids[from] = @ \cup {to}]
         IN IdGraph(nodes, edges, i + 1, next)

Ids(nodes) == IdGraph(nodes, Edges(nodes), 1, [order |-> <<>>, kids |-> <<>>, depth |-> <<>>])

\* RootQueue.add keeps the queue ordered by depth, stable for equal depths.
Rank(ids, q, k) ==
    LET before == SelectSeq(q, LAMBDA x : ids.depth[x] <= ids.depth[k])
        after  == SelectSeq(q, LAMBDA x : ids.depth[x] > ids.depth[k])
    IN before \o <<k>> \o after

RECURSIVE Hashed(_, _, _)
Hashed(session, ids, S) ==
    IF S = {} THEN <<>>
    ELSE LET slot(k) == <<Bucket(session, ids.order[k]), ids.order[k]>>
             k == CHOOSE x \in S : \A y \in S : slot(x)[1] < slot(y)[1] \/ (slot(x)[1] = slot(y)[1] /\ slot(x)[2] <= slot(y)[2])
         IN <<k>> \o Hashed(session, ids, S \ {k})

RECURSIVE RankAll(_, _, _)
RankAll(ids, q, new) == IF new = <<>> THEN q ELSE RankAll(ids, Rank(ids, q, Head(new)), Tail(new))

\* st.deg is the in-degree. A negative value marks ids that were emitted
\* before their in-degree dropped to zero by itself.
RECURSIVE Drain(_, _, _, _)
Drain(session, ids, q, st) ==
    IF q = <<>> THEN st
    ELSE LET k     == Head(q)
             deg   == [c \in DOMAIN st.deg |-> IF c \in ids.kids[k] THEN st.deg[c] - 1 ELSE st.deg[c]]
             ready == {c \in ids.kids[k] : deg[c] = 0}
         IN Drain(session, ids, RankAll(ids, Tail(q), Hashed(session, ids, ready)), [out |-> Append(st.out, k), deg |-> deg])

RECURSIVE ReachFrom(_, _, _)
ReachFrom(ids, frontier, seen) ==
    LET next == (UNION {ids.kids[k] : k \in frontier}) \ seen
    IN IF next = {} THEN seen ELSE ReachFrom(ids, next, seen \cup next)
Below(ids, k) == ReachFrom(ids, {k}, {})
SameComponent(ids, j, k) == j = k \/ (k \in Below(ids, j) /\ j \in Below(ids, k))

\* Resolver 2.0.27 skips components that another unfinished component leads
\* into. 1.9.27 takes the shallowest unfinished id wherever it is.
RECURSIVE BreakCycles(_, _, _)
BreakCycles(session, ids, st) ==
    LET open     == {k \in DOMAIN ids.order : st.deg[k] > 0}
        blocked  == IF session.resolver = 1 THEN {}
                    ELSE {k \in open : \E j \in open : ~SameComponent(ids, j, k)
                             /\ \E c \in ids.kids[j] \cap open : SameComponent(ids, c, k)}
        eligible == open \ blocked
        better(j, k) == \/ ids.depth[j] < ids.depth[k]
                        \/ ids.depth[j] = ids.depth[k] /\ st.deg[j] < st.deg[k]
                        \/ ids.depth[j] = ids.depth[k] /\ st.deg[j] = st.deg[k] /\ j <= k
    IN IF Len(st.out) >= Len(ids.order) THEN st.out
       ELSE LET k == CHOOSE x \in eligible : \A y \in eligible : better(x, y)
            IN BreakCycles(session, ids, Drain(session, ids, <<k>>, [st EXCEPT !.deg[k] = 0]))

Sorted(session, ids) ==
    LET deg   == [k \in DOMAIN ids.order |-> Cardinality({j \in DOMAIN ids.order : k \in ids.kids[j]})]
        roots == {k \in DOMAIN ids.order : deg[k] = 0}
    IN BreakCycles(session, ids, Drain(session, ids, RankAll(ids, <<>>, SelectSeq([k \in DOMAIN ids.order |-> k], LAMBDA k : k \in roots)), [out |-> <<>>, deg |-> deg]))

\* findCycles: one depth-first search over all ids, each expanded once.
RECURSIVE CyclesFrom(_, _, _, _, _)
CyclesFrom(session, ids, todo, stack, st) ==
    IF todo = <<>> THEN st
    ELSE LET k     == Head(todo)
             found == k \in Elems(stack)
             after == IF found
                      THEN [st EXCEPT !.cycles = @ \cup {Elems(SubSeq(stack, PosOf(stack, k), Len(stack)))}]
                      ELSE IF k \in st.visited THEN st
                      ELSE CyclesFrom(session, ids, Hashed(session, ids, ids.kids[k]), Append(stack, k),
                                      [st EXCEPT !.visited = @ \cup {k}])
         IN CyclesFrom(session, ids, Tail(todo), stack, after)

Cycles(session, ids) ==
    CyclesFrom(session, ids, [k \in DOMAIN ids.order |-> k], <<>>, [visited |-> {}, cycles |-> {}]).cycles

-----------------------------------------------------------------------------
(* ConflictResolver in 1.9.27, ClassicConflictResolver in 2.0.27 *)

\* JavaScopeDeriver
DeriveScope(parent, child) ==
    CASE child \in {"system", "test"}      -> child
      [] parent \in {"", "compile"}        -> child
      [] parent \in {"test", "runtime"}    -> parent
      [] parent \in {"system", "provided"} -> "provided"
      [] OTHER                             -> "runtime"

\* Rows carry the numbers of the nodes on their path. A shared node can
\* appear in several rows.
Last(r) == r.path[Len(r.path)]

\* State.deriveScope: managed scopes and those of resolved ids are final. It
\* reads the scope that the node has now, so a winner has the one that setScope
\* gave it, managed or not. A processed id without a winner keeps the declared
\* scope.
RECURSIVE PathScope(_, _, _, _)
PathScope(nodes, st, path, target) ==
    LET r == nodes[path[Len(path)]]
    IN IF ~target /\ r.key \in DOMAIN st.won
       THEN IF st.won[r.key] = 0 THEN r.scope ELSE st.scope[r.key]
       ELSE IF r.mscope THEN r.scope
       ELSE IF Len(path) = 1 THEN r.scope
       ELSE DeriveScope(PathScope(nodes, st, Front(path), FALSE), r.scope)

\* gatherConflictItems: walk through potential ancestors only, not through
\* losers, repeated lists, or other nodes with the wanted id.
Items(nodes, rows, st, key, ancestors) ==
    SelectSeq(rows, LAMBDA r :
        /\ nodes[r.node].key = key
        /\ \A p \in Elems(Front(r.path)) :
              /\ nodes[p].key # key
              /\ nodes[p].key \in ancestors
              /\ nodes[p].key \in DOMAIN st.won => st.won[nodes[p].key] \in {0, p})

\* NearestVersionSelector. Items come in visiting order. A shared node counts
\* at its first visit with its lowest depth. Each range is a hard constraint
\* for the group. If a new one rules the winner out, the candidates so far
\* are searched again. Among siblings from one range the higher version is
\* nearer. The result is 0 if no candidate satisfies all constraints.
Nearer(session, w, x, y) ==
    IF Front(x.node.at) = Front(y.node.at)
    THEN CompareVersions(session.resolver, w.items[x.node.version], w.items[y.node.version]) > 0
    ELSE x.depth < y.depth

RECURSIVE Best(_, _, _, _)
Best(session, w, items, best) ==
    IF items = <<>> THEN best
    ELSE Best(session, w, Tail(items),
              IF best = <<>> \/ Nearer(session, w, Head(items), best[1]) THEN <<Head(items)>> ELSE best)

RECURSIVE Choose(_, _, _, _, _, _)
Choose(session, w, items, ranges, candidates, best) ==
    IF items = <<>> THEN IF best = <<>> THEN 0 ELSE best[1].n
    ELSE LET x     == Head(items)
             all   == IF x.node.range = <<>> THEN ranges ELSE ranges \cup {x.node.range}
             ok(y) == \A r \in all : Allows(session.resolver, r, w.items[y.node.version])
             back  == all # ranges /\ best # <<>> /\ ~ok(best[1])
             now   == SelectSeq(Append(candidates, x), ok)
             next  == IF back THEN Best(session, w, now, <<>>)
                      ELSE IF ok(x) THEN Best(session, w, <<x>>, best) ELSE best
         IN IF back /\ next = <<>> THEN 0 ELSE Choose(session, w, Tail(items), all, now, next)

Nearest(session, w, nodes, items) ==
    LET first == SelectSeq([n \in DOMAIN items |-> n],
                           LAMBDA n : \A m \in 1..(n - 1) : items[m].node # items[n].node)
        depth(n) == MinOf({Len(items[m].path) : m \in {x \in DOMAIN items : items[x].node = items[n].node}})
    IN Choose(session, w, [i \in DOMAIN first |-> [n |-> items[first[i]].node, node |-> nodes[items[first[i]].node],
                                                   depth |-> depth(first[i])]], {}, <<>>, <<>>)

\* JavaScopeSelector: a system winner and the first direct item are final.
Strongest(S) ==
    LET T == IF Cardinality(S) > 1 THEN S \ {"system"} ELSE S
    IN IF Cardinality(T) = 1 THEN CHOOSE s \in T : TRUE
       ELSE IF "compile" \in T THEN "compile"
       ELSE IF "runtime" \in T THEN "runtime"
       ELSE IF "provided" \in T THEN "provided" ELSE "test"

SelectScope(nodes, st, items, winner) ==
    LET direct == {n \in DOMAIN items : Len(items[n].path) = 1}
    IN IF winner # 0 /\ nodes[winner].scope = "system" THEN "system"
       ELSE IF direct # {} THEN nodes[items[MinOf(direct)].node].scope
       ELSE Strongest({PathScope(nodes, st, items[n].path, TRUE) : n \in DOMAIN items})

\* st.won maps a processed key to the winning node, or 0 if none was left.
\* st.stuck names the conflicting nodes if the version selector finds no
\* solution (NearestVersionSelector.newFailure).
RECURSIVE Mediate(_, _, _, _, _, _, _, _, _)
Mediate(session, w, nodes, rows, ids, order, cycles, n, st) ==
    IF n > Len(order) \/ st.stuck # {} THEN st
    ELSE LET id     == order[n]
             key    == ids.order[id]
             around == UNION {c \in cycles : id \in c}
             anc    == st.anc \cup {ids.order[k] : k \in around}
             items  == Items(nodes, rows, st, key, anc)
             winner == IF items = <<>> THEN 0 ELSE Nearest(session, w, nodes, items)
             scope  == IF items = <<>> THEN "" ELSE SelectScope(nodes, st, items, winner)
         IN Mediate(session, w, nodes, rows, ids, order, cycles, n + 1,
                [won   |-> [k \in DOMAIN st.won \cup {key} |-> IF k = key THEN winner ELSE st.won[k]],
                 scope |-> [k \in DOMAIN st.won \cup {key} |-> IF k = key THEN scope ELSE st.scope[k]],
                 anc   |-> anc \cup {key},
                 stuck |-> IF winner # 0 THEN {} ELSE {Name(nodes[items[i].node].d) : i \in DOMAIN items}])

-----------------------------------------------------------------------------
(* Result: RepositoryUtils.toArtifacts and MavenProject.get*Classpath-     *)
(* Elements, in the order in which the resolved tree is walked.            *)

\* State.loser is false for an id without a winner. If a node of such an id
\* becomes reachable later, it stays, with its declared scope, and several
\* versions can stay side by side. The project's artifact set drops equal
\* artifacts after the first.
Alive(nodes, rows, won) == SelectSeq(rows, LAMBDA r : \A p \in Elems(r.path) : won[nodes[p].key] \in {0, p})
Kept(nodes, alive) ==
    LET same(m, n) == Art(nodes[alive[m].node].d) = Art(nodes[alive[n].node].d)
        index == SelectSeq([n \in DOMAIN alive |-> n], LAMBDA n : \A m \in 1..(n - 1) : ~same(m, n))
    IN [n \in DOMAIN index |-> alive[index[n]]]

Classpaths == [compile |-> {"compile", "provided", "system"},
               runtime |-> {"compile", "runtime"},
               test    |-> {"compile", "provided", "system", "runtime", "test"}]

Resolve(session, w) ==
    LET found  == Collected(session, w)
        nodes  == Marked(found.nodes)
        rows   == Rows(nodes)
        ids    == Ids(nodes)
        start  == [x \in {} |-> 0]
        final  == Mediate(session, w, nodes, rows, ids, Sorted(session, ids), Cycles(session, ids), 1,
                          [won |-> start, scope |-> start, anc |-> {}, stuck |-> {}])
        alive  == Alive(nodes, rows, final.won)
        kept   == Kept(nodes, alive)
        art(n) == LET r == nodes[kept[n].node] IN
                  [g |-> r.d.g, a |-> r.d.a, ver |-> r.d.ver, ext |-> Handler(r.d.type).ext, cls |-> r.d.cls,
                   type |-> r.d.type, file |-> r.d.path,
                   labels |-> [k \in DOMAIN kept[n].path |->
                                  LET x == nodes[kept[n].path[k]].d IN <<Key(x), x.ver>>],
                   scope |-> IF final.won[r.key] = 0 THEN r.scope ELSE final.scope[r.key],
                   trail |-> [k \in DOMAIN kept[n].path |-> nodes[kept[n].path[k]].d.a]]
        arts   == [n \in DOMAIN kept |-> art(n)]
        jar(x) == IF x.file # "" THEN x.file
                  ELSE x.a \o "-" \o x.ver \o (IF x.cls = "" THEN "" ELSE "-" \o x.cls) \o "." \o x.ext
        path(kind) == LET in == SelectSeq(arts, LAMBDA x : Handler(x.type).onPath /\ x.scope \in Classpaths[kind])
                      IN [n \in DOMAIN in |-> jar(in[n])]
        \* A cycle that is still in the resolved graph sends the next recursive
        \* visitor, JavaDependencyContextRefiner, into a StackOverflowError.
        \* DefaultArtifactResolver fails if a local path is not a file.
        \* An artifact without a POM is not in the repository at all.
        absent == {n \in DOMAIN arts : arts[n].file = "" /\ PomId(arts[n]) \notin DOMAIN w.poms}
        lost   == {n \in DOMAIN arts : arts[n].file # "" /\ arts[n].file \notin Elems(w.files)}
        dirty  == [i \in DOMAIN rows |->
                      [path  |-> [k \in DOMAIN rows[i].path |->
                                     LET r == nodes[rows[i].path[k]] IN r.d.a \o ":" \o r.d.ver],
                       scope |-> nodes[rows[i].node].scope, loop |-> rows[i].loop,
                       fixed |-> nodes[rows[i].node].mscope, file |-> nodes[rows[i].node].d.path]]
        \* DependencyCollectorDelegate.collectDependencies runs the transformer
        \* even after failures and adds its exception to them. Artifacts are
        \* resolved only if there was none, and DefaultArtifactResolver goes on
        \* after a missing one.
        causes == IF found.errors # {} \/ final.stuck # {}
                  THEN found.errors \cup {<<"version-conflict", x>> : x \in final.stuck}
                  ELSE {<<"unresolved", Label(arts[n])>> : n \in lost} \cup {<<"missing", Label(arts[n])>> : n \in absent}
        failed(why) == [status |-> why, causes |-> IF why = "endless" THEN {} ELSE causes, dirty |-> dirty, artifacts |-> <<>>,
                        compile |-> <<>>, runtime |-> <<>>, test |-> <<>>]
    IN IF "bad-descriptor" \in {e[1] : e \in found.errors} THEN failed("bad-descriptor")
       ELSE IF found.errors # {} THEN failed("no-version")
       ELSE IF final.stuck # {} THEN failed("version-conflict")
       ELSE IF \E n \in DOMAIN alive : alive[n].loop THEN failed("endless")
       ELSE IF lost # {} THEN failed("unresolved")
       ELSE IF absent # {} THEN failed("missing")
       ELSE [status |-> "ok", causes |-> {}, dirty |-> dirty, artifacts |-> arts,
             compile |-> path("compile"), runtime |-> path("runtime"), test |-> path("test")]
=============================================================================
