-------------------------- MODULE MavenResolution --------------------------
(***************************************************************************)
(* Maven 3 / Maven Resolver dependency collection and mediation.           *)
(*                                                                         *)
(* The algorithm abstracts a breadth-first collector with a skipper       *)
(* (BfDependencyCollector). Nodes are dequeued in (depth, declaration       *)
(* order); the first node of a groupId:artifactId (GA) wins, later ones    *)
(* are skipped and their subtrees are never visited.                       *)
(*                                                                         *)
(* The properties mix independent checks and shared helpers. They cover   *)
(* nearest wins, first declaration breaks ties, nodes under losers  *)
(* do not take part, exclusions / optional / test+provided filtering, root *)
(* dependencyManagement on transitive nodes, JavaScopeDeriver scope        *)
(* derivation and JavaScopeSelector widening.                              *)
(*                                                                         *)
(* Not modelled: version ranges, classifiers/types (a GA is one artifact), *)
(* transitive system scope, relocations, management declared below the root,          *)
(* multiple expansion contexts for the same winner, duplicate direct    *)
(* declarations (ASSUMEd away), parent POMs/BOM import (treat them as      *)
(* already flattened into Direct and Managed).                             *)
(***************************************************************************)
EXTENDS Naturals, Sequences, FiniteSets

CONSTANTS
    GA,      \* artifacts, identified by groupId:artifactId
    Ver,     \* versions; naturals, so "higher" is meaningful
    Graphs   \* candidate worlds: [direct, deps, managed] records

OrdinaryScopes == {"compile", "runtime", "provided", "test"}
Scopes == OrdinaryScopes \cup {"system"}
NoScope == "unset"

\* One <dependency> element.
DeclFor(allowed) == [ga : GA, ver : Ver, scope : allowed, optional : BOOLEAN, excl : SUBSET GA]

(***************************************************************************)
(* A world: the root POM's <dependencies> (direct), every published POM's  *)
(* <dependencies> (deps), and the root's <dependencyManagement> (managed). *)
(***************************************************************************)
WellFormed(gr) ==
    /\ gr.direct \in Seq(DeclFor(Scopes))
    /\ gr.deps \in [GA \X Ver -> Seq(DeclFor(OrdinaryScopes))]
    /\ \E D \in SUBSET GA :
          gr.managed \in [D -> [ver : Ver, scope : OrdinaryScopes \cup {NoScope}]]
    \* Maven's model builder rejects/merges duplicate direct declarations.
    /\ \A i, j \in 1..Len(gr.direct) : i # j => gr.direct[i].ga # gr.direct[j].ga

ASSUME Graphs # {}

\* Checked as an invariant (GraphWellFormed) rather than an ASSUME, so large
\* generated Graphs sets are not walked twice.

VARIABLES
    g,         \* the world being resolved; fixed after Init
    queue,     \* BFS work queue of nodes
    retained,  \* winners: nodes kept in the resolved tree
    skipped    \* losers: nodes dequeued after their GA already had a winner

vars == <<g, queue, retained, skipped>>

(***************************************************************************)
(* A node is identified by its path: the sequence of declaration indices   *)
(* from the root. dscope/opt keep the declared values, scope the derived   *)
(* one, excl the exclusions accumulated along the path (incl. its own).    *)
(***************************************************************************)
Root == [path |-> <<>>, ga |-> "<root>", ver |-> 0, scope |-> "compile",
         dscope |-> "compile", opt |-> FALSE, excl |-> {}]

Depth(n) == Len(n.path)
Range(s) == {s[i] : i \in DOMAIN s}

DeclsOf(n) ==
    IF n.path = <<>> THEN g.direct
    ELSE IF n.dscope = "system" THEN <<>> ELSE g.deps[<<n.ga, n.ver>>]

\* Direct system dependencies are leaves.
Derive(parent, child) ==
    CASE child = "test"                   -> "test"
      [] parent = "compile"               -> child
      [] parent \in {"test", "runtime"}   -> parent
      [] parent = "provided"              -> "provided"

\* Dependency selectors, applied to the declaration before management:
\* exclusions everywhere, optional and test/provided only below depth 1.
Selected(parent, d) ==
    /\ d.ga \notin parent.excl
    /\ parent.path # <<>> => (~d.optional /\ d.scope \in {"compile", "runtime"})

\* Root dependencyManagement overrides version (and scope, if set) of
\* transitive nodes only; direct declarations keep what they say.
MkChild(parent, i, d) ==
    LET transitive == parent.path # <<>>
        managed    == transitive /\ d.ga \in DOMAIN g.managed
        ver        == IF managed THEN g.managed[d.ga].ver ELSE d.ver
        \* A managed scope is final. It is not derived from the parent.
        scope      == IF managed /\ g.managed[d.ga].scope # NoScope
                        THEN g.managed[d.ga].scope ELSE Derive(parent.scope, d.scope)
    IN  [path   |-> Append(parent.path, i),
         ga     |-> d.ga,
         ver    |-> ver,
         scope  |-> scope,
         dscope |-> d.scope,
         opt    |-> d.optional,
         excl   |-> parent.excl \cup d.excl]

Children(n) ==
    LET ds      == DeclsOf(n)
        Keep(i) == Selected(n, ds[i])
        idx     == SelectSeq([i \in 1..Len(ds) |-> i], Keep)
    IN  [k \in 1..Len(idx) |-> MkChild(n, idx[k], ds[idx[k]])]

-----------------------------------------------------------------------------
Init ==
    /\ g \in Graphs
    /\ queue = Children(Root)
    /\ retained = {}
    /\ skipped = {}

Collect ==
    /\ queue # <<>>
    /\ LET n == Head(queue) IN
         IF \E m \in retained : m.ga = n.ga
           THEN /\ skipped' = skipped \cup {n}
                /\ queue' = Tail(queue)
                /\ UNCHANGED retained
           ELSE /\ retained' = retained \cup {n}
                /\ queue' = Tail(queue) \o Children(n)
                /\ UNCHANGED skipped
    /\ UNCHANGED g

Finished == queue = <<>>

Next == Collect \/ (Finished /\ UNCHANGED vars)

Spec == Init /\ [][Next]_vars /\ WF_vars(Collect)

-----------------------------------------------------------------------------
(* Result *)

Occurrences == retained \cup skipped   \* every eligible node met in the graph

Rank(s) == CASE s = "compile"  -> 4 [] s = "runtime" -> 3
             [] s = "provided" -> 2 [] s = "test"    -> 1

Widest(S) == CHOOSE s \in S : \A t \in S : Rank(s) >= Rank(t)

\* JavaScopeSelector: a direct dependency keeps its scope; otherwise the
\* widest scope among all occurrences of the GA wins.
\* Recompute each path through its retained parent. On a repeated GA use
\* its original path scope to bound cyclic conflicts. This fallback is provisional.
RECURSIVE ScopeAt(_, _)
ScopeAt(n, seen) ==
    IF Depth(n) = 1 \/ n.ga \in seen THEN n.scope
    ELSE LET ViaParent(o) ==
                LET parent == CHOOSE p \in retained :
                                 p.path = SubSeq(o.path, 1, Depth(o) - 1)
                IN IF o.ga \in DOMAIN g.managed /\ g.managed[o.ga].scope # NoScope
                   THEN g.managed[o.ga].scope
                   ELSE Derive(ScopeAt(parent, seen \cup {n.ga}), o.dscope)
         IN Widest({ViaParent(o) : o \in {x \in Occurrences : x.ga = n.ga}})

EffectiveScope(n) == ScopeAt(n, {})

Resolved == {[ga |-> n.ga, ver |-> n.ver, scope |-> EffectiveScope(n)] : n \in retained}

-----------------------------------------------------------------------------
(* Properties *)

GraphWellFormed == WellFormed(g)

TypeOK ==
    /\ g \in Graphs
    /\ queue \in Seq([path : Seq(Nat \ {0}), ga : GA, ver : Ver, scope : Scopes,
                      dscope : Scopes, opt : BOOLEAN, excl : SUBSET GA])
    /\ \A n \in Occurrences : n.ga \in GA /\ n.ver \in Ver /\ n.scope \in Scopes

\* At most one version of each GA ends up in the tree.
OneVersionPerGA == \A n, m \in retained : n.ga = m.ga => n = m

\* Same-length paths ordered by declaration order (= DFS pre-order).
LexLess(p, q) ==
    \E k \in 1..Len(p) : /\ k <= Len(q)
                         /\ p[k] < q[k]
                         /\ \A j \in 1..(k - 1) : p[j] = q[j]

\* Nearest wins; at equal depth the first declaration wins.
NearestWins ==
    Finished =>
      \A n \in retained, o \in Occurrences :
         (o.ga = n.ga /\ o # n) =>
            \/ Depth(n) < Depth(o)
            \/ Depth(n) = Depth(o) /\ LexLess(n.path, o.path)

\* What you declare directly is what you get.
DirectWins ==
    Finished =>
      \A i \in 1..Len(g.direct) :
         \E n \in retained : n.path = <<i>> /\ n.ver = g.direct[i].ver

\* Every retained node hangs off a retained parent through a real,
\* selected declaration: nothing appears out of thin air.
Sound ==
    \A n \in retained :
       Depth(n) > 1 =>
         \E p \in retained : /\ p.path = SubSeq(n.path, 1, Depth(n) - 1)
                             /\ n \in Range(Children(p))

\* Every selected child of a winner was considered, and its GA resolved.
Complete ==
    Finished =>
      /\ \A n \in retained : Range(Children(n)) \subseteq Occurrences
      /\ \A o \in Occurrences : \E n \in retained : n.ga = o.ga

\* An exclusion on any ancestor keeps the GA out of that subtree.
ExclusionsHonoured ==
    \A n, a \in retained :
       (Depth(a) < Depth(n) /\ a.path = SubSeq(n.path, 1, Depth(a))) =>
          n.ga \notin a.excl

\* optional, test and provided are not transitive.
NonTransitiveScopes ==
    \A n \in retained : Depth(n) > 1 =>
        ~n.opt /\ n.dscope \in {"compile", "runtime"}

\* Root dependencyManagement wins over every transitive version.
ManagedVersionWins ==
    \A n \in retained :
       (Depth(n) > 1 /\ n.ga \in DOMAIN g.managed) => n.ver = g.managed[n.ga].ver

\* Each GA is expanded at most once, so the work is bounded even with cycles.
Bounded == Cardinality(retained) <= Cardinality(GA)

Termination == <>Finished

(***************************************************************************)
(* NOT a property of Maven; checked to get a counterexample. Nearest-wins  *)
(* happily picks an older version than one deeper in the graph.            *)
(***************************************************************************)
HighestVersionWins ==
    Finished => \A n \in retained, o \in Occurrences : o.ga = n.ga => n.ver >= o.ver
=============================================================================
