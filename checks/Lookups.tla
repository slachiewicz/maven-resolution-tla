------------------------------ MODULE Lookups ------------------------------
(***************************************************************************)
(* Helpers of the diagnostic at the end of Predict.tla. They are a module  *)
(* of their own because TLC orders the fields of a record by the place     *)
(* where it first reads their names. Read last, they leave the bytes of    *)
(* predictions.json alone.                                                 *)
(***************************************************************************)
EXTENDS Naturals, Sequences, Resolver, Effective

Coordinates(x) == x.g \o ":" \o x.a \o ":" \o x.ver
Above(session, w, pom, kind) ==
    LET m == Interpolate(session, w, Assemble(session, w, pom, kind), kind)
    IN {Coordinates(t) : t \in Elems(pom.parent)}
       \cup (IF "parent" \in m.errors THEN {}
             ELSE {Coordinates(d) : d \in {x \in Elems(m.managed) : x.type = "pom" /\ x.scope = "import"}})

\* The POMs of the collected nodes, winners or not. A local path has none.
Asked(nodes) == {PomId(n.d) : n \in {x \in Elems(nodes) : x.d.path = ""}}
\* The ranges for which no version was found.
Unlisted(errors) == {e[2] : e \in {x \in errors : x[1] = "no-version"}}
=============================================================================
