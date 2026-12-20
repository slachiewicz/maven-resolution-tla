------------------------------ MODULE Replay ------------------------------
EXTENDS MC_scenario, Json

ExportResult ==
    Finished => JsonSerialize("world.json",
        [direct |-> g.direct, managed |-> g.managed, result |-> Resolved,
         poms |-> {[ga |-> key[1], ver |-> key[2], deps |-> g.deps[key]]
                    : key \in DOMAIN g.deps}])

\* First path derives test for u and x. The second widens u to runtime.
WideGraphs == {[gr EXCEPT !.deps[<<"u", 1>>] = <<Dep("x", 1)>>] : gr \in MC_Graphs}
WideResult == Finished => Resolved = Expected \cup {R("x", 1, "runtime")}
=============================================================================
