------------------------------ MODULE Versions ------------------------------
(***************************************************************************)
(* Version order and ranges of maven-resolver-util: GenericVersion,        *)
(* GenericVersionRange and UnionVersionRange.                              *)
(*                                                                         *)
(* The translator splits a version string into items [kind, n, s]. kind is *)
(* "int" with value n, "qualifier" with its rank n (alpha -5, beta -4,     *)
(* milestone -3, rc and cr -2, snapshot -1, ga, final and release 0,       *)
(* sp 1), or "string" with character codes s. Out of bounds: numbers of    *)
(* ten or more digits, and the min and max markers.                        *)
(***************************************************************************)
LOCAL INSTANCE Integers
LOCAL INSTANCE Sequences

Sign(n) == IF n < 0 THEN -1 ELSE IF n > 0 THEN 1 ELSE 0
IsNumber(item) == item.kind = "int"

\* Item.compareTo(null)
ToNothing(item) == IF item.kind = "string" THEN 1 ELSE Sign(item.n)

RECURSIVE CompareCodes(_, _, _)
CompareCodes(s, t, i) ==
    IF i > Len(s) \/ i > Len(t) THEN Sign(Len(s) - Len(t))
    ELSE IF s[i] # t[i] THEN Sign(s[i] - t[i]) ELSE CompareCodes(s, t, i + 1)

KindRank(item) == CASE item.kind = "int" -> 4 [] item.kind = "string" -> 3 [] item.kind = "qualifier" -> 2

CompareItems(x, y) ==
    IF x.kind # y.kind THEN Sign(KindRank(x) - KindRank(y))
    ELSE IF x.kind = "string" THEN CompareCodes(x.s, y.s, 1) ELSE Sign(x.n - y.n)

\* GenericVersion.trimPadding, from the last item to the second. end is the
\* last index of the current run of numbers or non-numbers. Zero items at the
\* end of such a run are dropped, unless the run has only one item and
\* something follows it.
RECURSIVE Trim(_, _, _, _)
Trim(items, i, end, number) ==
    IF i <= 1 THEN items
    ELSE LET item    == items[i]
             changed == number # IF IsNumber(item) THEN "yes" ELSE "no"
             last    == IF changed THEN i ELSE end
             drop    == /\ last = i
                        /\ i = Len(items) \/ IsNumber(items[i - 1]) = IsNumber(item)
                        /\ ToNothing(item) = 0
         IN Trim(IF drop THEN SubSeq(items, 1, i - 1) \o SubSeq(items, i + 1, Len(items)) ELSE items,
                 i - 1, IF drop THEN last - 1 ELSE last, IF IsNumber(item) THEN "yes" ELSE "no")

Trimmed(items) == Trim(items, Len(items), Len(items), "unknown")

\* GenericVersion.comparePadding. only is "any", "yes" for numbers or "no".
RECURSIVE Padding(_, _, _)
Padding(items, i, only) ==
    IF i > Len(items) THEN 0
    ELSE IF only # "any" /\ (only = "yes") # IsNumber(items[i]) THEN Padding(items, i + 1, only)
    ELSE IF ToNothing(items[i]) # 0 THEN ToNothing(items[i]) ELSE Padding(items, i + 1, only)

\* Resolver 2 compares the first items directly if only one is a number.
RECURSIVE CompareFrom(_, _, _, _, _)
CompareFrom(resolver, x, y, i, number) ==
    IF i > Len(x) /\ i > Len(y) THEN 0
    ELSE IF i > Len(x) THEN -Padding(y, i, "any")
    ELSE IF i > Len(y) THEN Padding(x, i, "any")
    ELSE IF IsNumber(x[i]) # IsNumber(y[i])
         THEN IF resolver = 2 /\ i = 1 THEN CompareItems(x[1], y[1])
              ELSE IF number = IsNumber(x[i]) THEN Padding(x, i, IF number THEN "yes" ELSE "no")
              ELSE -Padding(y, i, IF number THEN "yes" ELSE "no")
    ELSE IF CompareItems(x[i], y[i]) # 0 THEN CompareItems(x[i], y[i])
    ELSE CompareFrom(resolver, x, y, i + 1, IsNumber(x[i]))

\* Negative, zero or positive as x is lower than, equal to or higher than y.
CompareVersions(resolver, x, y) == CompareFrom(resolver, Trimmed(x), Trimmed(y), 1, TRUE)

\* A range is [low, lowIn, high, highIn] with item sequences, <<>> for an
\* open end. A constraint is a sequence of ranges and allows their union.
InRange(resolver, range, v) ==
    /\ range.low # <<>> => LET c == CompareVersions(resolver, range.low, v) IN c < 0 \/ (c = 0 /\ range.lowIn)
    /\ range.high # <<>> => LET c == CompareVersions(resolver, v, range.high) IN c < 0 \/ (c = 0 /\ range.highIn)

Allows(resolver, constraint, v) == \E i \in DOMAIN constraint : InRange(resolver, constraint[i], v)
=============================================================================
