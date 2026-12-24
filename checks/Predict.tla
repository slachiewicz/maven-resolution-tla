------------------------------ MODULE Predict ------------------------------
EXTENDS Naturals, Sequences, Json, Resolver

\* Reads worlds.json, writes predictions.json. One evaluation per world and
\* session. No state space is explored.
VARIABLE done
Input == JsonDeserialize("worlds.json")

ASSUME JsonSerialize("predictions.json",
    [i \in DOMAIN Input.worlds |->
        [n \in DOMAIN Input.sessions |-> Resolve(Input.sessions[n], Input.worlds[i])]])

Init == done = TRUE
Next == UNCHANGED done
=============================================================================
