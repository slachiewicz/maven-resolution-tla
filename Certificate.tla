----------------------------- MODULE Certificate -----------------------------
(***************************************************************************)
(* An independent check of a resolution result, for conflict identities    *)
(* with extension and classifier and for version ranges. It extends        *)
(* Reference.tla, which knows group and artifact only.                     *)
(*                                                                         *)
(* It does not compute a resolution. It enumerates the declaration paths   *)
(* and states what a set of winners must satisfy:                          *)
(*   the parent of a winner is a winner;                                   *)
(*   for each identity, the candidates are the paths whose parent is a     *)
(*   winner, and all their ranges hold for the winner;                     *)
(*   the winner is the shallowest candidate that satisfies them, then the  *)
(*   highest version among children of one parent, then the first          *)
(*   declaration;                                                          *)
(*   an identity with candidates has a winner.                             *)
(* In a world without cycles this has one solution. Worlds with a cycle,   *)
(* a relocation or a local path are not covered. No operator of            *)
(* Resolver.tla is used. Versions.tla is shared and is checked against     *)
(* the Resolver classes by checks/versions.py.                             *)
(***************************************************************************)
LOCAL INSTANCE Naturals
LOCAL INSTANCE Sequences
LOCAL INSTANCE FiniteSets
LOCAL INSTANCE Versions

Identity(d) ==
    CASE d.type \in {"", "jar", "ejb", "maven-plugin"} -> <<d.g, d.a, "jar", d.cls>>
      [] d.type = "test-jar" -> <<d.g, d.a, "jar", IF d.cls = "" THEN "tests" ELSE d.cls>>
      [] d.type = "ejb-client" -> <<d.g, d.a, "jar", IF d.cls = "" THEN "client" ELSE d.cls>>
      [] d.type = "java-source" -> <<d.g, d.a, "jar", IF d.cls = "" THEN "sources" ELSE d.cls>>
      [] d.type = "javadoc" -> <<d.g, d.a, "jar", IF d.cls = "" THEN "javadoc" ELSE d.cls>>
      [] OTHER -> <<d.g, d.a, d.type, d.cls>>

\* The first managed version of the identity, below direct dependencies.
Fixed(w, d) ==
    LET hits == {i \in DOMAIN w.managed : Identity(w.managed[i]) = Identity(d) /\ w.managed[i].ver # ""}
    IN IF hits = {} THEN d.ver ELSE w.managed[CHOOSE i \in hits : \A j \in hits : i <= j].ver

Barred(w, d) ==
    {d.excl[i] : i \in DOMAIN d.excl} \cup
    UNION {{w.managed[i].excl[j] : j \in DOMAIN w.managed[i].excl} :
              i \in {n \in DOMAIN w.managed : Identity(w.managed[n]) = Identity(d)}}

\* Every version that a declaration can stand for.
Meanings(w, d, ver) ==
    IF ver \notin DOMAIN w.ranges THEN {ver}
    ELSE LET c == w.ranges[ver]
         IN IF Len(c) = 1 /\ c[1].low = c[1].high /\ c[1].low # <<>> THEN {c[1].text}
            ELSE LET ga == d.g \o ":" \o d.a IN
                 IF ga \notin DOMAIN w.available THEN {}
                 ELSE {w.available[ga][i] : i \in {n \in DOMAIN w.available[ga] :
                                                   Allows(2, c, w.items[w.available[ga][n]])}}

\* A path is a sequence of <<declaration index, version>>. The set of rows,
\* with a row marked bad where the certificate does not apply.
RECURSIVE Paths(_, _, _, _, _)
Paths(w, ds, prefix, above, barred) ==
    UNION {LET d       == ds[i]
               ver     == IF prefix = <<>> THEN d.ver ELSE Fixed(w, d)
               id      == Identity(d)
               hidden  == \/ \E x \in barred : x.g \in {"*", d.g} /\ x.a \in {"*", d.a}
                          \/ prefix # <<>> /\ (d.optional \/ d.scope \in {"test", "provided"})
               row(v)  == [path |-> Append(prefix, <<i, v>>), id |-> id, ver |-> v,
                           range |-> IF ver \in DOMAIN w.ranges THEN w.ranges[ver] ELSE <<>>,
                           bad |-> id \in above]
               pom(v)  == d.g \o ":" \o d.a \o ":" \o v
               below(v) == IF id \in above \/ d.type \in {"war", "ear", "rar"} \/ pom(v) \notin DOMAIN w.poms THEN {}
                           ELSE Paths(w, w.poms[pom(v)].deps, Append(prefix, <<i, v>>), above \cup {id},
                                      barred \cup Barred(w, d))
           IN IF hidden THEN {} ELSE UNION {{row(v)} \cup below(v) : v \in Meanings(w, d, ver)}
           : i \in DOMAIN ds}

Simple(w) ==
    /\ \A id \in DOMAIN w.poms : w.poms[id].moved = <<>>
    /\ w.files = <<>>
    /\ \A i \in DOMAIN w.direct : w.direct[i].path = ""

Parent(p) == SubSeq(p, 1, Len(p) - 1)

\* q comes before p: shallower, or the higher version below the same parent
\* (NearestVersionSelector.isNearer), or first in declaration order.
Before(w, q, p) ==
    LET a == q.path b == p.path n == Len(a)
        fork == CHOOSE k \in 1..n : a[k] # b[k] /\ \A j \in 1..(k - 1) : a[j] = b[j]
    IN \/ Len(a) < Len(b)
       \/ /\ Len(a) = Len(b)
          /\ a # b
          /\ LET higher == CompareVersions(2, w.items[a[fork][2]], w.items[b[fork][2]])
             IN IF q.id = p.id /\ fork = n /\ higher # 0 THEN higher > 0
                ELSE a[fork][1] < b[fork][1] \/ (a[fork][1] = b[fork][1] /\ higher > 0)

\* won is a set of paths of [id, ver], outermost first.
Certified(w, won) ==
    LET rows  == Paths(w, w.direct, <<>>, {}, {})
        \* Names along a path, to compare with the result.
        label(r) == [k \in DOMAIN r.path |->
                        LET s == CHOOSE x \in rows : x.path = SubSeq(r.path, 1, k) IN <<s.id, s.ver>>]
        winners == {r \in rows : label(r) \in won /\ \A q \in rows : label(q) = label(r) => ~Before(w, q, r)}
        open(r) == Len(r.path) = 1 \/ \E x \in winners : x.path = Parent(r.path)
        rivals(id) == {r \in rows : r.id = id /\ open(r)}
        fits(r, S) == \A x \in S : x.range = <<>> \/ Allows(2, x.range, w.items[r.ver])
    IN IF ~Simple(w) \/ \E r \in rows : r.bad THEN "not covered"
       ELSE IF /\ {label(r) : r \in winners} = won
               /\ \A r \in winners : open(r)
               /\ \A id \in {r.id : r \in {x \in rows : open(x)}} :
                     LET S == rivals(id) W == {r \in winners : r.id = id} IN
                     /\ Cardinality(W) = 1
                     /\ \A r \in W : r \in S /\ fits(r, S) /\ \A q \in S : fits(q, S) => ~Before(w, q, r)
            THEN "certified" ELSE "refuted"
=============================================================================
