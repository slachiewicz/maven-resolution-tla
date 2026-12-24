------------------------------ MODULE Predict ------------------------------
EXTENDS Naturals, Sequences, Json, Resolver, Certificate

\* Reads worlds.json, writes predictions.json. One evaluation per world and
\* session. No state space is explored. Timing matters only for the answers to
\* version ranges in bf, so the "early" and "last" results of other worlds are left out as <<>>.
VARIABLE done
Input == JsonDeserialize("worlds.json")

Same(session, world) ==
    session.timing # "late" /\ (session.collector = "df" \/ DOMAIN world.ranges = {})

ASSUME JsonSerialize("predictions.json",
    [i \in DOMAIN Input.worlds |->
        [n \in DOMAIN Input.sessions |->
            IF Same(Input.sessions[n], Input.worlds[i]) THEN <<>>
            ELSE Resolve(Input.sessions[n], Input.worlds[i])]])

\* The certificate describes the intended result, so it is applied to df of
\* 2.0.27, which has none of the cache effects of bf.
Reference == [resolver |-> 2, collector |-> "df", skipper |-> "none", timing |-> "late"]
ASSUME JsonSerialize("certificates.json",
    [i \in DOMAIN Input.worlds |->
        LET r == Resolve(Reference, Input.worlds[i])
        IN IF r.status # "ok" \/ \E n \in DOMAIN r.dirty : r.dirty[n].loop THEN "not covered"
           ELSE Certified(Input.worlds[i], {r.artifacts[n].labels : n \in DOMAIN r.artifacts})])

Init == done = TRUE
Next == UNCHANGED done
=============================================================================
