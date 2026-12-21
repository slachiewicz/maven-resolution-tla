------------------------------ MODULE MC_scopes ------------------------------
EXTENDS MC_reference

\* A single direct a -> b -> c chain. Both optionality flags, exclusions
\* and every supported root/child scope pair vary independently.
ScopeKeys == {"a", "b", "c"}
ScopeWorld(parent, child, outer, inner, xs) ==
    [direct |-> <<[Dep("a", 1) EXCEPT !.scope = parent, !.optional = outer, !.excl = xs]>>,
     managed |-> [x \in {} |-> [ver |-> 1, scope |-> NoScope]],
     deps |-> [key \in ScopeKeys \X {1} |->
         CASE key[1] = "a" -> <<[Dep("b", 1) EXCEPT !.scope = child, !.optional = inner]>>
           [] key[1] = "b" -> <<Dep("c", 1)>>
           [] OTHER -> <<>>]]

ScopeWorlds ==
    {ScopeWorld(p, c, a, b, xs) :
        p \in Scopes, c \in OrdinaryScopes, a \in BOOLEAN, b \in BOOLEAN,
        xs \in {{}, {"b"}, {"c"}}}

\* Independent table for this chain. A direct optional flag never changes
\* visibility in the declaring project. A nested optional flag hides b and c.
Entry(id, s) == [ga |-> id, ver |-> 1, scope |-> s]
ChainResult ==
    LET a == g.direct[1]
        b == g.deps[<<"a", 1>>][1]
        downstream == IF a.scope = "compile" THEN b.scope ELSE a.scope
    IN {Entry("a", a.scope)} \cup
       (IF a.scope = "system" \/ b.optional \/ "b" \in a.excl \/
           b.scope \in {"test", "provided"}
        THEN {}
        ELSE {Entry("b", downstream)} \cup
             (IF "c" \in a.excl THEN {} ELSE {Entry("c", downstream)}))

ScopeAgreement == Finished => Resolved = ChainResult
=============================================================================
