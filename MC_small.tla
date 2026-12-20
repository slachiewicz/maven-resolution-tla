------------------------------ MODULE MC_small ------------------------------
EXTENDS MC_exhaustive

\* Four root variants times four choices per published POM, including cycles.
SmallVer == {1}
SmallDeps == {<<>>} \cup {<<Dep(x, 1)>> : x \in E_GA}
SmallGraphs ==
    {[direct |-> <<[Dep("a", 1) EXCEPT !.scope = s],
                   [Dep("b", 1) EXCEPT !.excl = xs]>>,
      deps |-> p, managed |-> [x \in {} |-> [ver |-> 1, scope |-> NoScope]]] :
        s \in {"compile", "test"}, xs \in {{}, {"c"}},
        p \in [E_GA \X SmallVer -> SmallDeps]}

\* Force evaluation of the result, including recursion through cyclic conflicts.
ResultTyped == Finished =>
    /\ Resolved \subseteq [ga : GA, ver : Ver, scope : Scopes]
    /\ Cardinality(Resolved) = Cardinality(retained)
=============================================================================
