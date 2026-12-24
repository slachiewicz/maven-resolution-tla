------------------------------ MODULE Predict ------------------------------
EXTENDS Naturals, Sequences, Json, Resolver, Certificate, Effective

\* Reads worlds.json, writes predictions.json. One evaluation per world and
\* session. No state space is explored. Timing matters only for the answers to
\* version ranges in bf, so the "early" and "last" results of other worlds are left out as <<>>.
VARIABLE done
Input == JsonDeserialize("worlds.json")

Same(session, world) ==
    session.timing # "late" /\ (session.collector = "df" \/ DOMAIN world.ranges = {})

\* What the Resolver sees: the project's effective declarations and, for every
\* POM, those of its descriptor. An invalid descriptor counts as empty
\* (ArtifactDescriptorPolicy.IGNORE_INVALID), but one whose parent or BOM is
\* missing fails the collection.
Descriptor(session, w, id) ==
    LET reactor == id \in DOMAIN w.modules
        e == IF reactor THEN Effective(session, w, w.modules[id], "project")
             ELSE Effective(session, w, w.poms[id], "descriptor")
    IN [deps |-> IF e.errors = {} THEN e.deps ELSE <<>>, managed |-> IF e.errors = {} THEN e.managed ELSE <<>>,
        moved |-> IF e.errors = {} THEN e.moved ELSE <<>>, broken |-> e.errors \cap {"parent", "import"} # {}]

Flat(session, w, project) ==
    [direct |-> project.deps, managed |-> project.managed, files |-> w.files, available |-> w.available,
     items |-> w.items, ranges |-> w.ranges,
     poms |-> [id \in DOMAIN w.poms \cup DOMAIN w.modules |-> Descriptor(session, w, id)]]

ModelError == [status |-> "model-error", causes |-> {}, dirty |-> <<>>, artifacts |-> <<>>, compile |-> <<>>, runtime |-> <<>>,
               test |-> <<>>]

Whole(session, w) ==
    LET project == Effective(session, w, w.app, "project")
        siblings == ModuleErrors(session, w)
        result  == IF project.errors # {} \/ siblings # {} THEN ModelError ELSE Resolve(session, Flat(session, w, project))
    IN [status |-> result.status, causes |-> result.causes, dirty |-> result.dirty, artifacts |-> result.artifacts,
        compile |-> result.compile, runtime |-> result.runtime, test |-> result.test,
        errors |-> project.errors, siblings |-> siblings, effective |-> project.deps, management |-> project.managed]

ASSUME JsonSerialize("predictions.json",
    [i \in DOMAIN Input.worlds |->
        [n \in DOMAIN Input.sessions |->
            IF Same(Input.sessions[n], Input.worlds[i]) THEN <<>>
            ELSE Whole(Input.sessions[n], Input.worlds[i])]])

\* The certificate describes the intended result, so it is applied to df of
\* 2.0.27, which has none of the cache effects of bf.
Reference == [resolver |-> 2, collector |-> "df", skipper |-> "none", timing |-> "late"]
ASSUME JsonSerialize("certificates.json",
    [i \in DOMAIN Input.worlds |->
        LET w       == Input.worlds[i]
            project == Effective(Reference, w, w.app, "project")
            flat    == Flat(Reference, w, project)
            r       == Resolve(Reference, flat)
        IN IF project.errors # {} \/ ModuleErrors(Reference, w) # {} THEN "not covered"
           ELSE IF r.status # "ok" \/ \E n \in DOMAIN r.dirty : r.dirty[n].loop THEN "not covered"
           ELSE Certified(flat, {r.artifacts[n].labels : n \in DOMAIN r.artifacts})])

Init == done = TRUE
Next == UNCHANGED done
=============================================================================
