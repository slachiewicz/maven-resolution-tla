------------------------------ MODULE Predict ------------------------------
EXTENDS Naturals, Sequences, Json, Resolver

\* Reads worlds.json, writes predictions.json. One evaluation per world and
\* session. No state space is explored. Timing matters only for the answers to
\* version ranges in bf, so other "early" results are left out as <<>>.
VARIABLE done
Input == JsonDeserialize("worlds.json")

Same(session, world) ==
    session.timing = "early" /\ (session.collector = "df" \/ DOMAIN world.ranges = {})

ASSUME JsonSerialize("predictions.json",
    [i \in DOMAIN Input.worlds |->
        [n \in DOMAIN Input.sessions |->
            IF Same(Input.sessions[n], Input.worlds[i]) THEN <<>>
            ELSE Resolve(Input.sessions[n], Input.worlds[i])]])

Init == done = TRUE
Next == UNCHANGED done
=============================================================================
