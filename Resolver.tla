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
(*   poms            : [id -> [deps, managed]] with id = "artifact:version"*)
(* A dependency is [a, ver, scope, optional, excl, path]. scope "" is      *)
(* unset, excl is a sequence of artifact names, path is a systemPath,      *)
(* "" if absent. files is the sequence of system paths that exist.         *)
(* A session is [sorter |-> "flat" (1.9.27) or "scc" (2.0.27),             *)
(*   collector |-> "bf" or "df", skipper |-> "ga", "gav" or "none"].       *)
(***************************************************************************)
LOCAL INSTANCE Naturals
LOCAL INSTANCE Sequences
LOCAL INSTANCE FiniteSets

Elems(s) == {s[i] : i \in DOMAIN s}
Front(p) == SubSeq(p, 1, Len(p) - 1)
MinOf(S) == CHOOSE m \in S : \A n \in S : m <= n
PosOf(s, x) == CHOOSE i \in DOMAIN s : s[i] = x
Prefix(p, q) == Len(p) <= Len(q) /\ SubSeq(q, 1, Len(p)) = p

PomId(d) == d.a \o ":" \o d.ver
Key(d) == d.a
Declared(scope) == IF scope = "" THEN "compile" ELSE scope

-----------------------------------------------------------------------------
(* Collection: DfDependencyCollector and BfDependencyCollector with the    *)
(* DataPool and skipper, ClassicDependencyManager, and the scope, optional *)
(* and exclusion selectors of MavenRepositorySystemUtils.newSession.       *)

\* ClassicDependencyManager: the first entry that sets a property wins.
ManagedValue(managed, key, field) ==
    LET hits == {i \in DOMAIN managed : Key(managed[i]) = key /\ managed[i][field] # ""}
    IN IF hits = {} THEN "" ELSE managed[MinOf(hits)][field]

\* Exclusions of all matching entries accumulate and also reach direct
\* dependencies. Everything else applies from depth two.
ManagedExclusions(managed, key) ==
    UNION {Elems(managed[i].excl) : i \in {j \in DOMAIN managed : Key(managed[j]) = key}}

\* PremanagedDependency.create. A managed scope other than system drops the
\* local path, system scope takes the managed one.
Manage(managed, depth, d) ==
    LET key   == Key(d)
        far   == depth >= 2
        ver   == IF far THEN ManagedValue(managed, key, "ver") ELSE ""
        scope == IF far THEN ManagedValue(managed, key, "scope") ELSE ""
        path  == IF far THEN ManagedValue(managed, key, "path") ELSE ""
        final == IF scope = "" THEN Declared(d.scope) ELSE scope
    IN [a      |-> d.a,
        ver    |-> IF ver = "" THEN d.ver ELSE ver,
        scope  |-> final,
        mscope |-> scope # "",
        excl   |-> Elems(d.excl) \cup ManagedExclusions(managed, key),
        path   |-> IF scope # "" /\ scope # "system" THEN ""
                   ELSE IF final = "system" /\ path # "" THEN path ELSE d.path]

\* Selectors see the declaration before management.
Selects(ctx, d) ==
    /\ d.a \notin ctx.excl
    /\ Len(ctx.path) > 0 => ~d.optional /\ Declared(d.scope) \notin {"test", "provided"}

\* A node of the collected graph. `at' is its declaration path, `list' the
\* path of the node that owns its child list. Three cases share a list: a
\* cycle, where a key repeats on the path, uses the ancestor's children; a
\* DataPool hit uses those of the first node with the same artifact, selector
\* and manager; every other node owns its list. An artifact with a local path
\* lacks a descriptor. DefaultDependencyCycle.find ignores the version.
Node(ctx, i, d, list) ==
    [at |-> Append(ctx.path, i), list |-> list, key |-> Key(d), a |-> d.a, ver |-> d.ver,
     scope |-> d.scope, mscope |-> d.mscope, file |-> d.path]

Put(f, k, v) == [x \in DOMAIN f \cup {k} |-> IF x = k THEN v ELSE f[x]]

\* From depth two on, managers and the scope and optional selectors are equal,
\* so that artifact and exclusions identify a pool entry.
PoolKey(ctx, d) == <<PomId(d), ctx.excl \cup d.excl>>
Deps(w, d) == IF d.path # "" \/ PomId(d) \notin DOMAIN w.poms THEN <<>> ELSE w.poms[PomId(d)].deps
Enter(ctx, i, d) == [path |-> Append(ctx.path, i), keys |-> Append(ctx.keys, Key(d)),
                     excl |-> ctx.excl \cup d.excl]

\* DfDependencyCollector.process
RECURSIVE Df(_, _, _, _, _)
Df(w, ds, i, ctx, st) ==
    IF i > Len(ds) THEN st
    ELSE IF ~Selects(ctx, ds[i]) THEN Df(w, ds, i + 1, ctx, st)
    ELSE LET d    == Manage(w.managed, Len(ctx.path) + 1, ds[i])
             own  == Append(ctx.path, i)
             key  == PoolKey(ctx, d)
             above == {k \in DOMAIN ctx.keys : ctx.keys[k] = Key(d)}
             hit  == Deps(w, d) # <<>> /\ key \in DOMAIN st.pool
             node == Node(ctx, i, d, IF above # {} THEN SubSeq(own, 1, MinOf(above))
                                     ELSE IF hit THEN st.pool[key] ELSE own)
             here == [st EXCEPT !.nodes = Append(@, node)]
             opens == above = {} /\ ~hit /\ Deps(w, d) # <<>>
         IN Df(w, ds, i + 1, ctx,
               IF opens THEN Df(w, Deps(w, d), 1, Enter(ctx, i, d), [here EXCEPT !.pool = Put(@, key, own)])
               ELSE here)

\* BfDependencyCollector queues selected dependencies and asks for their
\* descriptors at once. ParallelDescriptorResolver keys the answer by id,
\* without the local path, and processDependency replaces the artifact with
\* the one in the answer. So the first request for an id decides the local
\* path of all nodes with that id, and with it whether they have children.
\* asked maps an id to that path.
Queue(w, ds, ctx) ==
    LET index == SelectSeq([i \in DOMAIN ds |-> i], LAMBDA i : Selects(ctx, ds[i]))
    IN [n \in DOMAIN index |->
           [ctx |-> ctx, i |-> index[n], d |-> Manage(w.managed, Len(ctx.path) + 1, ds[index[n]])]]

RECURSIVE Ask(_, _)
Ask(asked, queue) ==
    IF queue = <<>> THEN asked
    ELSE LET d == Head(queue).d IN
         Ask(IF PomId(d) \in DOMAIN asked THEN asked
             ELSE [id \in DOMAIN asked \cup {PomId(d)} |->
                      IF id = PomId(d) THEN d.path ELSE asked[id]], Tail(queue))

\* DefaultDependencyResolutionSkipper. level counts nodes per depth, at gives
\* the coordinate of a visited node, left the coordinate of the leftmost
\* expansion per artifact, won the cached artifacts, and forced the nodes that
\* were expanded again because they lie left of an earlier expansion. An
\* artifact includes its local path. session.skipper is
\*   "ga"   1.9.27 true, 2.0.27 versionless: other versions and duplicates
\*   "gav"  2.0.27 versioned: duplicates only
\*   "none" false
NoSkips == [level |-> <<>>, at |-> [x \in {} |-> <<>>], left |-> [x \in {} |-> <<>>], won |-> {}, forced |-> {}]

Skip(session, sk, node) ==
    LET depth  == Len(node.at)
        level  == [n \in 1..(IF depth > Len(sk.level) THEN depth ELSE Len(sk.level)) |->
                      (IF n <= Len(sk.level) THEN sk.level[n] ELSE 0) + (IF n = depth THEN 1 ELSE 0)]
        own    == <<depth, level[depth]>>
        art    == <<node.key, node.ver, node.file>>
        rival  == session.skipper = "ga" /\ \E x \in sk.won : x[1] = node.key /\ x[2] # node.ver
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
                    ELSE [seen EXCEPT !.left = Put(@, art, own), !.won = IF clean THEN @ \cup {art} ELSE @]]

\* A cycle node is added without asking the skipper, and so is a node whose
\* child list is in the pool.
RECURSIVE Bf(_, _, _, _)
Bf(session, w, queue, st) ==
    IF queue = <<>> THEN st
    ELSE LET q     == Head(queue)
             own   == Append(q.ctx.path, q.i)
             above == {k \in DOMAIN q.ctx.keys : q.ctx.keys[k] = Key(q.d)}
             d     == [q.d EXCEPT !.path = st.asked[PomId(q.d)]]
             deps  == IF q.d.path # "" THEN <<>> ELSE Deps(w, d)
             hit   == deps # <<>> /\ PoolKey(q.ctx, q.d) \in DOMAIN st.pool
             node  == Node(q.ctx, q.i, d, IF above # {} THEN SubSeq(own, 1, MinOf(above))
                                            ELSE IF hit THEN st.pool[PoolKey(q.ctx, q.d)] ELSE own)
             skip  == IF above # {} \/ hit THEN [expand |-> FALSE, sk |-> st.sk] ELSE Skip(session, st.sk, node)
             opens == skip.expand /\ deps # <<>>
             more  == IF opens THEN Queue(w, deps, Enter(q.ctx, q.i, q.d)) ELSE <<>>
         IN Bf(session, w, Tail(queue) \o more,
               [nodes |-> Append(st.nodes, node), sk |-> skip.sk, asked |-> Ask(st.asked, more),
                pool |-> IF opens THEN Put(st.pool, PoolKey(q.ctx, q.d), own) ELSE st.pool])

Collected(session, w) ==
    LET top   == [path |-> <<>>, keys |-> <<>>, excl |-> {}]
        first == Queue(w, w.direct, top)
        none  == [x \in {} |-> <<>>]
    IN IF session.collector = "df" THEN Df(w, w.direct, 1, top, [nodes |-> <<>>, pool |-> none]).nodes
       ELSE Bf(session, w, first, [nodes |-> <<>>, pool |-> none, sk |-> NoSkips, asked |-> Ask(none, first)]).nodes

\* Node numbers in a child list, in declaration order.
ListOf(nodes, owner) ==
    LET S == {n \in DOMAIN nodes : Len(nodes[n].at) = Len(owner) + 1 /\ Front(nodes[n].at) = owner}
        Last(n) == nodes[n].at[Len(owner) + 1]
        RECURSIVE Order(_)
        Order(T) == IF T = {} THEN <<>>
                    ELSE LET n == CHOOSE x \in T : \A y \in T : Last(x) <= Last(y)
                         IN <<n>> \o Order(T \ {n})
    IN Order(S)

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
Enqueue(ids, q, k) ==
    LET before == SelectSeq(q, LAMBDA x : ids.depth[x] <= ids.depth[k])
        after  == SelectSeq(q, LAMBDA x : ids.depth[x] > ids.depth[k])
    IN before \o <<k>> \o after

RECURSIVE Ascending(_)
Ascending(S) == IF S = {} THEN <<>> ELSE LET k == MinOf(S) IN <<k>> \o Ascending(S \ {k})

RECURSIVE EnqueueAll(_, _, _)
EnqueueAll(ids, q, S) ==
    IF S = {} THEN q ELSE LET k == MinOf(S) IN EnqueueAll(ids, Enqueue(ids, q, k), S \ {k})

\* st.deg is the in-degree. A negative value marks ids that were emitted
\* before their in-degree dropped to zero by itself.
RECURSIVE Drain(_, _, _)
Drain(ids, q, st) ==
    IF q = <<>> THEN st
    ELSE LET k     == Head(q)
             deg   == [c \in DOMAIN st.deg |-> IF c \in ids.kids[k] THEN st.deg[c] - 1 ELSE st.deg[c]]
             ready == {c \in ids.kids[k] : deg[c] = 0}
         IN Drain(ids, EnqueueAll(ids, Tail(q), ready), [out |-> Append(st.out, k), deg |-> deg])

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
        blocked  == IF session.sorter = "flat" THEN {}
                    ELSE {k \in open : \E j \in open : ~SameComponent(ids, j, k)
                             /\ \E c \in ids.kids[j] \cap open : SameComponent(ids, c, k)}
        eligible == open \ blocked
        better(j, k) == \/ ids.depth[j] < ids.depth[k]
                        \/ ids.depth[j] = ids.depth[k] /\ st.deg[j] < st.deg[k]
                        \/ ids.depth[j] = ids.depth[k] /\ st.deg[j] = st.deg[k] /\ j <= k
    IN IF Len(st.out) >= Len(ids.order) THEN st.out
       ELSE LET k == CHOOSE x \in eligible : \A y \in eligible : better(x, y)
            IN BreakCycles(session, ids, Drain(ids, <<k>>, [st EXCEPT !.deg[k] = 0]))

Sorted(session, ids) ==
    LET deg   == [k \in DOMAIN ids.order |-> Cardinality({j \in DOMAIN ids.order : k \in ids.kids[j]})]
        roots == {k \in DOMAIN ids.order : deg[k] = 0}
    IN BreakCycles(session, ids, Drain(ids, EnqueueAll(ids, <<>>, roots), [out |-> <<>>, deg |-> deg]))

\* findCycles: one depth-first search over all ids, each expanded once.
RECURSIVE CyclesFrom(_, _, _, _)
CyclesFrom(ids, todo, stack, st) ==
    IF todo = <<>> THEN st
    ELSE LET k     == Head(todo)
             found == k \in Elems(stack)
             after == IF found
                      THEN [st EXCEPT !.cycles = @ \cup {Elems(SubSeq(stack, PosOf(stack, k), Len(stack)))}]
                      ELSE IF k \in st.visited THEN st
                      ELSE CyclesFrom(ids, Ascending(ids.kids[k]), Append(stack, k),
                                      [st EXCEPT !.visited = @ \cup {k}])
         IN CyclesFrom(ids, Tail(todo), stack, after)

Cycles(ids) ==
    CyclesFrom(ids, [k \in DOMAIN ids.order |-> k], <<>>, [visited |-> {}, cycles |-> {}]).cycles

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

\* State.deriveScope: managed scopes and those of resolved ids are final. A
\* processed id without a winner keeps the declared scope.
RECURSIVE PathScope(_, _, _, _)
PathScope(nodes, st, path, target) ==
    LET r == nodes[path[Len(path)]]
    IN IF r.mscope THEN r.scope
       ELSE IF ~target /\ r.key \in DOMAIN st.won
            THEN IF st.won[r.key] = 0 THEN r.scope ELSE st.scope[r.key]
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

\* NearestVersionSelector without ranges: lowest depth, then first visited.
\* A shared node counts at its first visit with its lowest depth.
Nearest(items) ==
    LET first    == {n \in DOMAIN items : \A m \in DOMAIN items : m < n => items[m].node # items[n].node}
        depth(n) == MinOf({Len(items[m].path) : m \in {x \in DOMAIN items : items[x].node = items[n].node}})
        best     == {n \in first : \A m \in first : depth(n) <= depth(m)}
    IN items[MinOf(best)].node

\* JavaScopeSelector: a system winner and the first direct item are final.
Strongest(S) ==
    LET T == IF Cardinality(S) > 1 THEN S \ {"system"} ELSE S
    IN IF Cardinality(T) = 1 THEN CHOOSE s \in T : TRUE
       ELSE IF "compile" \in T THEN "compile"
       ELSE IF "runtime" \in T THEN "runtime"
       ELSE IF "provided" \in T THEN "provided" ELSE "test"

SelectScope(nodes, st, items, winner) ==
    LET direct == {n \in DOMAIN items : Len(items[n].path) = 1}
    IN IF nodes[winner].scope = "system" THEN "system"
       ELSE IF direct # {} THEN nodes[items[MinOf(direct)].node].scope
       ELSE Strongest({PathScope(nodes, st, items[n].path, TRUE) : n \in DOMAIN items})

\* st.won maps a processed key to the winning node, or 0 if none was left.
RECURSIVE Mediate(_, _, _, _, _, _, _)
Mediate(nodes, rows, ids, order, cycles, n, st) ==
    IF n > Len(order) THEN st
    ELSE LET id     == order[n]
             key    == ids.order[id]
             around == UNION {c \in cycles : id \in c}
             anc    == st.anc \cup {ids.order[k] : k \in around}
             items  == Items(nodes, rows, st, key, anc)
             winner == IF items = <<>> THEN 0 ELSE Nearest(items)
             scope  == IF items = <<>> THEN "" ELSE SelectScope(nodes, st, items, winner)
         IN Mediate(nodes, rows, ids, order, cycles, n + 1,
                [won   |-> [k \in DOMAIN st.won \cup {key} |-> IF k = key THEN winner ELSE st.won[k]],
                 scope |-> [k \in DOMAIN st.won \cup {key} |-> IF k = key THEN scope ELSE st.scope[k]],
                 anc   |-> anc \cup {key}])

-----------------------------------------------------------------------------
(* Result: RepositoryUtils.toArtifacts and MavenProject.get*Classpath-     *)
(* Elements, in the order in which the resolved tree is walked.            *)

\* State.loser is false for an id without a winner. If a node of such an id
\* becomes reachable later, it stays, with its declared scope, and several
\* versions can stay side by side. The project's artifact set drops equal
\* artifacts after the first.
Kept(nodes, rows, won) ==
    LET alive == SelectSeq(rows, LAMBDA r : \A p \in Elems(r.path) : won[nodes[p].key] \in {0, p})
        same(m, n) == LET x == nodes[alive[m].node] y == nodes[alive[n].node]
                      IN x.key = y.key /\ x.ver = y.ver
        index == SelectSeq([n \in DOMAIN alive |-> n], LAMBDA n : \A m \in 1..(n - 1) : ~same(m, n))
    IN [n \in DOMAIN index |-> alive[index[n]]]

Classpaths == [compile |-> {"compile", "provided", "system"},
               runtime |-> {"compile", "runtime"},
               test    |-> {"compile", "provided", "system", "runtime", "test"}]

Resolve(session, w) ==
    LET nodes  == Collected(session, w)
        rows   == Rows(nodes)
        ids    == Ids(nodes)
        start  == [x \in {} |-> 0]
        final  == Mediate(nodes, rows, ids, Sorted(session, ids), Cycles(ids), 1,
                          [won |-> start, scope |-> start, anc |-> {}])
        kept   == Kept(nodes, rows, final.won)
        names(path) == [k \in DOMAIN path |-> nodes[path[k]].a]
        art(n) == LET r == nodes[kept[n].node]
                  IN [a |-> r.a, ver |-> r.ver, file |-> r.file,
                      scope |-> IF final.won[r.key] = 0 THEN r.scope ELSE final.scope[r.key],
                      trail |-> names(kept[n].path)]
        arts   == [n \in DOMAIN kept |-> art(n)]
        jar(x) == IF x.file # "" THEN x.file ELSE x.a \o "-" \o x.ver \o ".jar"
        path(kind) == LET in == SelectSeq(arts, LAMBDA x : x.scope \in Classpaths[kind])
                      IN [n \in DOMAIN in |-> jar(in[n])]
        \* DefaultArtifactResolver fails if a local path is not a file.
        lost   == {n \in DOMAIN arts : arts[n].file # "" /\ arts[n].file \notin Elems(w.files)}
    IN [status    |-> IF lost = {} THEN "ok" ELSE "unresolved",
        dirty     |-> [i \in DOMAIN rows |->
                          [path  |-> [k \in DOMAIN rows[i].path |->
                                         LET r == nodes[rows[i].path[k]] IN r.a \o ":" \o r.ver],
                           scope |-> nodes[rows[i].node].scope, loop |-> rows[i].loop]],
        artifacts |-> arts,
        compile   |-> path("compile"), runtime |-> path("runtime"), test |-> path("test")]
=============================================================================
