---------------------------- MODULE MC_scenario ----------------------------
(***************************************************************************)
(* One hand-built world that exercises every rule, with the result Maven   *)
(* gives written out as Expected.                                          *)
(*                                                                         *)
(*  root ─┬─ t:1 (test) ── u:1                     u via t, scope test    *)
(*        ├─ b:1 excl x ── c:1 ─┬─ d:2             deeper → loses to d:1  *)
(*        │                     └─ x:1             excluded by b          *)
(*        ├─ e:1 ─┬─ d:1 ── b:1                    cycle → skipped        *)
(*        │       ├─ o:1 (optional)                not transitive         *)
(*        │       └─ p:1 (provided)                not transitive         *)
(*        ├─ f:1 ─┬─ g:1                           tie, first decl wins   *)
(*        │       └─ u:1 (runtime)                 widens u to runtime    *)
(*        └─ h:1 ─┬─ g:2                           tie, loses             *)
(*                └─ k:1 → managed to k:3          k:1's x:1 never seen   *)
(*                                                                         *)
(* The b → c → d:2 vs e → d:1 part is the example from Maven's             *)
(* "Introduction to the Dependency Mechanism".                             *)
(***************************************************************************)
EXTENDS MavenResolution

Dep(ga, v)       == [ga |-> ga, ver |-> v, scope |-> "compile", optional |-> FALSE, excl |-> {}]
WithScope(d, s)  == [d EXCEPT !.scope = s]
Optional(d)      == [d EXCEPT !.optional = TRUE]
Excluding(d, xs) == [d EXCEPT !.excl = xs]

MC_GA  == {"b", "c", "d", "e", "f", "g", "h", "k", "o", "p", "t", "u", "x"}
MC_Ver == {1, 2, 3}

MC_Direct ==
    << WithScope(Dep("t", 1), "test"),
       Excluding(Dep("b", 1), {"x"}),
       Dep("e", 1),
       Dep("f", 1),
       Dep("h", 1) >>

MC_Deps ==
    [c \in MC_GA \X MC_Ver |->
        CASE c = <<"t", 1>> -> << Dep("u", 1) >>
          [] c = <<"b", 1>> -> << Dep("c", 1) >>
          [] c = <<"c", 1>> -> << Dep("d", 2), Dep("x", 1) >>
          [] c = <<"e", 1>> -> << Dep("d", 1), Optional(Dep("o", 1)),
                                  WithScope(Dep("p", 1), "provided") >>
          [] c = <<"d", 1>> -> << Dep("b", 1) >>
          [] c = <<"f", 1>> -> << Dep("g", 1), WithScope(Dep("u", 1), "runtime") >>
          [] c = <<"h", 1>> -> << Dep("g", 2), Dep("k", 1) >>
          [] c = <<"k", 1>> -> << Dep("x", 1) >>
          [] OTHER          -> << >>]

MC_Managed == [x \in {"k"} |-> [ver |-> 3, scope |-> NoScope]]

MC_Graphs == {[direct |-> MC_Direct, deps |-> MC_Deps, managed |-> MC_Managed]}

R(ga, v, s) == [ga |-> ga, ver |-> v, scope |-> s]

Expected ==
    { R("t", 1, "test"), R("b", 1, "compile"), R("e", 1, "compile"),
      R("f", 1, "compile"), R("h", 1, "compile"),
      R("c", 1, "compile"), R("d", 1, "compile"), R("g", 1, "compile"),
      R("k", 3, "compile"), R("u", 1, "runtime") }

MatchesMaven == Finished => Resolved = Expected
=============================================================================
