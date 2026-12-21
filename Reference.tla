----------------------------- MODULE Reference -----------------------------
EXTENDS MavenResolution

\* Preorder traversal with path-local filtering and cycle cutoff.
\* Keep losing branches until the separate mediation pass.
RECURSIVE Walk(_, _, _, _, _)
Walk(ds, i, prefix, ancestors, blocked) ==
    IF i > Len(ds) THEN <<>>
    ELSE LET d == ds[i]
             rest == Walk(ds, i + 1, prefix, ancestors, blocked)
             version == IF prefix # <<>> /\ d.ga \in DOMAIN g.managed
                        THEN g.managed[d.ga].ver ELSE d.ver
             path == Append(prefix, i)
             row == [ga |-> d.ga, ver |-> version, path |-> path]
         IN IF d.ga \in blocked \cup ancestors \/
               (prefix # <<>> /\ (d.optional \/ d.scope \in {"test", "provided"}))
            THEN rest
            ELSE IF d.scope = "system" THEN <<row>> \o rest
            ELSE <<row>> \o Walk(g.deps[<<d.ga, version>>], 1, path,
                                  ancestors \cup {d.ga}, blocked \cup d.excl) \o rest

\* At each depth take the first DFS index for each as-yet unresolved GA
\* whose parent survived. No collector queue or path ordering helper.
RECURSIVE Mediate(_, _, _)
Mediate(rows, depth, won) ==
    LET eligible == {i \in DOMAIN rows :
            /\ Len(rows[i].path) = depth
            /\ depth = 1 \/ \E p \in won : p.path = SubSeq(rows[i].path, 1, depth - 1)
            /\ \A p \in won : p.ga # rows[i].ga}
        first == {i \in eligible : \A j \in eligible : j < i => rows[j].ga # rows[i].ga}
    IN IF first = {} THEN won
       ELSE Mediate(rows, depth + 1, won \cup {rows[i] : i \in first})

SameWinners ==
    Finished =>
        Mediate(Walk(g.direct, 1, <<>>, {}, {}), 1, {}) =
            {[ga |-> n.ga, ver |-> n.ver, path |-> n.path] : n \in retained}
=============================================================================
