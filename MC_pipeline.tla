---------------------------- MODULE MC_pipeline ----------------------------
(***************************************************************************)
(* Resolver.tla against the queue algorithm in MavenResolution.tla, on the *)
(* worlds of MC_conflicts, MC_scopes and a set with managed scopes below   *)
(* every direct scope. The two share no operator.                          *)
(***************************************************************************)
EXTENDS MC_scopes, TLC

RECURSIVE SetToSeq(_)
SetToSeq(S) == IF S = {} THEN <<>> ELSE LET x == CHOOSE y \in S : TRUE IN <<x>> \o SetToSeq(S \ {x})

Pipeline == INSTANCE Resolver

Flat(d) == [g |-> "g", type |-> "", cls |-> "", a |-> d.ga, ver |-> ToString(d.ver), scope |-> d.scope, optional |-> d.optional,
            excl |-> SetToSeq({[g |-> "g", a |-> x] : x \in d.excl}), path |-> IF d.scope = "system" THEN d.ga \o ".jar" ELSE ""]
Id(k) == "g:" \o k[1] \o ":" \o ToString(k[2])
FlatAll(ds) == [i \in DOMAIN ds |-> Flat(ds[i])]
ToWorld ==
    [direct  |-> FlatAll(g.direct),
     managed |-> LET names == SetToSeq(DOMAIN g.managed)
                 IN [i \in DOMAIN names |->
                       [g |-> "g", type |-> "", cls |-> "", a |-> names[i], ver |-> ToString(g.managed[names[i]].ver),
                        scope |-> IF g.managed[names[i]].scope = NoScope THEN "" ELSE g.managed[names[i]].scope,
                        optional |-> FALSE, excl |-> <<>>, path |-> ""]],
     poms    |-> [id \in {Id(k) : k \in DOMAIN g.deps} |->
                    [deps |-> FlatAll(g.deps[CHOOSE k \in DOMAIN g.deps : Id(k) = id]),
                     managed |-> <<>>, moved |-> <<>>, broken |-> FALSE]],
     available |-> [x \in {} |-> <<>>],
     ranges  |-> [x \in {} |-> <<>>],
     items   |-> [v \in {ToString(n) : n \in Ver} |-> <<>>],
     files   |-> SetToSeq({ga \o ".jar" : ga \in GA})]

\* The trail of each winner, with version and scope.
Trail(n) == [k \in 1..Depth(n) |-> (CHOOSE m \in retained : m.path = SubSeq(n.path, 1, k)).ga]
Winners == {<<n.ga, ToString(n.ver), EffectiveScope(n), Trail(n)>> : n \in retained}

SamePipeline ==
    Finished => \A resolver \in {1, 2}, collector \in {"bf", "df"} :
        LET r == Pipeline!Resolve(
                    [resolver |-> resolver, collector |-> collector, skipper |-> "gav",
                     manager |-> "classic", timing |-> "late"], ToWorld)
        IN {<<x.a, x.ver, x.scope, x.trail>> : x \in Pipeline!Elems(r.artifacts)} = Winners

\* a -> b -> c with b managed. A managed scope is final: it is not derived
\* from the parent (State.deriveScope, MANAGED_SCOPE).
ManagedWorlds ==
    {[ScopeWorld(p, c, FALSE, FALSE, {}) EXCEPT
        !.managed = [x \in {"b"} |-> [ver |-> 1, scope |-> m]]] :
        p \in OrdinaryScopes, c \in {"compile", "runtime"}, m \in OrdinaryScopes}

ManagedScopeFinal ==
    (Finished /\ g \in ManagedWorlds) => \E r \in Resolved : r.ga = "b" /\ r.scope = g.managed["b"].scope

PipelineWorlds == ScopeWorlds \cup ManagedWorlds
=============================================================================
