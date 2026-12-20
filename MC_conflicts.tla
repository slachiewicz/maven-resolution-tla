----------------------------- MODULE MC_conflicts -----------------------------
EXTENDS MC_reference

\* 2 orders x 2 exclusions x 4 version pairs x 4 managed choices
\* x 2 optional flags x 3 scopes x 3^2 possible c subtrees = 3456.
Keys == {"a", "b", "c", "d"}
Management == Manageds \cup
    {[x \in {"c"} |-> [ver |-> 2, scope |-> "runtime"]]}
Below == {<<>>, <<Dep("d", 1)>>, <<Dep("b", 1)>>}

World(reverse, xs, left, right, mgmt, opt, scope, sub) ==
    LET a == [Dep("a", 1) EXCEPT !.excl = xs]
        b == Dep("b", 1)
    IN [direct |-> IF reverse THEN <<b, a>> ELSE <<a, b>>,
        managed |-> mgmt,
        deps |-> [k \in Keys \X E_Ver |->
            CASE k = <<"a", 1>> ->
                     <<[Dep("c", left) EXCEPT !.optional = opt, !.scope = scope],
                       Dep("d", 2)>>
              [] k = <<"b", 1>> -> <<Dep("c", right)>>
              [] k[1] = "c" -> sub[k[2]]
              [] OTHER -> <<>>]]

Conflicts ==
    {World(r, xs, l, v, m, o, s, p) :
        r \in BOOLEAN, xs \in {{}, {"c"}}, l \in E_Ver, v \in E_Ver,
        m \in Management, o \in BOOLEAN, s \in {"compile", "provided", "runtime"},
        p \in [E_Ver -> Below]}
=============================================================================
