--------------------------- MODULE MC_exhaustive ---------------------------
(***************************************************************************)
(* Every world over 3 GAs x 2 versions in which each POM has at most one   *)
(* compile dependency, the root declares a:? (compile or test) then b:?    *)
(* (with or without an exclusion of c), and c is unmanaged or managed to   *)
(* either version. Cycles, diamonds, self-loops and version conflicts all  *)
(* occur. 7^6 * 2 * 2 * 2 * 2 * 3 = 5,647,152 worlds.                      *)
(***************************************************************************)
EXTENDS MavenResolution

Dep(ga, v) == [ga |-> ga, ver |-> v, scope |-> "compile", optional |-> FALSE, excl |-> {}]

E_GA  == {"a", "b", "c"}
E_Ver == {1, 2}

PomDeps == {<< >>} \cup {<< Dep(x, v) >> : x \in E_GA, v \in E_Ver}

Directs ==
    { << [Dep("a", va) EXCEPT !.scope = sa], [Dep("b", vb) EXCEPT !.excl = xs] >> :
        va \in E_Ver, sa \in {"compile", "test"}, vb \in E_Ver, xs \in {{}, {"c"}} }

Manageds ==
    { [x \in {} |-> [ver |-> 1, scope |-> NoScope]] } \cup
    { [x \in {"c"} |-> [ver |-> v, scope |-> NoScope]] : v \in E_Ver }

\* MCInit enumerates the worlds itself; Graphs only has to satisfy the ASSUME.
E_Graphs == {[direct |-> << >>, deps |-> [c \in E_GA \X E_Ver |-> << >>],
              managed |-> [x \in {} |-> [ver |-> 1, scope |-> NoScope]]]}
\* Same worlds, enumerated one at a time by TLC instead of materialised as a set.
MCInit ==
    /\ \E d \in Directs, m \in Manageds, p \in [E_GA \X E_Ver -> PomDeps] :
          g = [direct |-> d, deps |-> p, managed |-> m]
    /\ queue = Children(Root)
    /\ retained = {}
    /\ skipped = {}

MCSpec == MCInit /\ [][Next]_vars
=============================================================================
