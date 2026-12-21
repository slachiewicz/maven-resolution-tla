------------------------------ MODULE Replay ------------------------------
EXTENDS MC_scenario, Json, Reference

ExportResult ==
    Finished => JsonSerialize("world.json",
        [direct |-> g.direct, managed |-> g.managed, result |-> Resolved,
         winners |-> {[path |-> n.path, ga |-> n.ga] : n \in retained},
         poms |-> {[ga |-> key[1], ver |-> key[2], deps |-> g.deps[key]]
                    : key \in DOMAIN g.deps}])

\* First path derives test for u and x. The second widens u to runtime.
WideGraphs == {[gr EXCEPT !.deps[<<"u", 1>>] = <<Dep("x", 1)>>] : gr \in MC_Graphs}
WideResult == Finished => Resolved = Expected \cup {R("x", 1, "runtime")}

\* b and e both lead to d. Only the b branch excludes x.
Diamond(reverse, otherVersion) ==
    LET b == Excluding(Dep("b", 1), {"x"})
        e == Dep("e", 1)
    IN {[direct |-> IF reverse THEN <<e, b>> ELSE <<b, e>>,
         managed |-> [a \in {} |-> [ver |-> 1, scope |-> NoScope]],
         deps |-> [k \in MC_GA \X MC_Ver |->
            CASE k = <<"b", 1>> -> <<Dep("d", 1)>>
              [] k = <<"e", 1>> -> <<Dep("d", otherVersion)>>
              [] k = <<"d", 1>> -> <<Dep("x", 1)>>
              [] k = <<"d", 2>> -> <<Dep("k", 1)>>
              [] OTHER -> <<>>]]}

ExcludedFirst == Diamond(FALSE, 1)
OpenFirst == Diamond(TRUE, 1)
VersionFirst == Diamond(FALSE, 2)
VersionReverse == Diamond(TRUE, 2)

\* Selection tests the declared scope before applying root management.
ManagedCase(declared, target) ==
    {[direct |-> <<Dep("b", 1)>>,
      managed |-> [a \in {"d"} |-> [ver |-> 2, scope |-> target]],
      deps |-> [k \in MC_GA \X MC_Ver |->
            IF k = <<"b", 1>> THEN <<WithScope(Dep("d", 1), declared)>> ELSE <<>>]]}
TestToCompile == ManagedCase("test", "compile")
CompileToTest == ManagedCase("compile", "test")
Filtered == Finished => Resolved = {R("b", 1, "compile")}
ManagedTest == Finished => Resolved = {R("b", 1, "compile"), R("d", 2, "test")}

\* Two levels below the widened u, with and without a back edge.
Deep(cyclic) ==
    {[gr EXCEPT !.deps[<<"x", 1>>] = <<Dep("o", 1)>>,
                !.deps[<<"o", 1>>] = IF cyclic THEN <<Dep("u", 1)>> ELSE <<>>]
        : gr \in WideGraphs}
DeepWide == Deep(FALSE)
CycleWide == Deep(TRUE)
DeepResult == Finished => Resolved = Expected \cup {R("x", 1, "runtime"), R("o", 1, "runtime")}

\* Same conflict, opposite order. Scope selection is independent of the path
\* that wins the version tie. Both paths lead to a child of d.
ScopePair(reverse) ==
    LET b == WithScope(Dep("b", 1), "provided")
        e == WithScope(Dep("e", 1), "runtime")
    IN {[gr EXCEPT !.direct = IF reverse THEN <<e, b>> ELSE <<b, e>>]
         : gr \in OpenFirst}
ProvidedFirst == ScopePair(FALSE)
RuntimeFirst == ScopePair(TRUE)
PairResult == Finished => Resolved =
    {R("b", 1, "provided"), R("e", 1, "runtime"),
     R("d", 1, "runtime"), R("x", 1, "runtime")}

\* Same d POM in every case. Only the system file ignores the descriptor.
DirectCase(d) == {[gr EXCEPT !.direct = <<d>>] : gr \in OpenFirst}
SystemFile == DirectCase(WithScope(Dep("d", 1), "system"))
ProvidedFile == DirectCase(WithScope(Dep("d", 1), "provided"))
DirectOptional == DirectCase(Optional(Dep("d", 1)))
NestedOptional == {[gr EXCEPT !.direct = <<Dep("e", 1)>>,
                              !.deps[<<"e", 1>>] = <<Optional(Dep("d", 1))>>]
                      : gr \in OpenFirst}
SystemResult == Finished => Resolved = {R("d", 1, "system")}
ProvidedResult == Finished => Resolved = {R("d", 1, "provided"), R("x", 1, "provided")}
OptionalResult == Finished => Resolved = {R("d", 1, "compile"), R("x", 1, "compile")}
NestedResult == Finished => Resolved = {R("e", 1, "compile")}
=============================================================================
