------------------------------ MODULE Predict ------------------------------
EXTENDS Naturals, Sequences, Json, Resolver, Certificate, Effective, Lookups

\* Reads worlds.json, writes predictions.json, descriptors.json and certificates.json, and on request lookups.json. One evaluation per world and
\* session. No state space is explored. Timing matters only for the answers to
\* version ranges in bf, so the "early" and "last" results of other worlds are left out as <<>>.
VARIABLE done
Input == JsonDeserialize("worlds.json")
Wanted(part) == part \in Elems(Input.wanted)

\* A Resolver alone differs only in the BOMs that a project leaves in the cache, which needs a command line.
Same(session, world) ==
    \/ session.timing # "late" /\ (session.collector = "df" \/ DOMAIN world.ranges = {})
    \/ session.alone /\ DOMAIN world.user = {}

\* What the Resolver sees: the project's effective declarations and, for every
\* POM, those of its descriptor. An invalid descriptor counts as empty
\* (ArtifactDescriptorPolicy.IGNORE_INVALID), but one whose parent or BOM is
\* missing fails the collection. DefaultArtifactDescriptorReader.loadPom returns
\* the model of a reactor module before it looks for a relocation.
Descriptor(session, w, id) ==
    LET reactor == id \in DOMAIN w.modules
        e == IF reactor THEN Effective(session, w, w.modules[id], "project")
             ELSE Effective(session, w, w.poms[id], "descriptor")
    IN [deps |-> IF e.errors = {} THEN e.deps ELSE <<>>, managed |-> IF e.errors = {} THEN e.managed ELSE <<>>,
        moved |-> IF e.errors = {} /\ ~reactor THEN e.moved ELSE <<>>, valid |-> e.errors = {},
        broken |-> e.errors \cap {"parent", "import"} # {}]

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

ASSUME Wanted("predictions") => JsonSerialize("predictions.json",
    [i \in DOMAIN Input.worlds |->
        [n \in DOMAIN Input.sessions |->
            IF Same(Input.sessions[n], Input.worlds[i]) THEN <<>>
            ELSE Whole(Input.sessions[n], Input.worlds[i])]])

\* The certificate describes the intended result, so it is applied to df of
\* 2.0.27, which has none of the cache effects of bf.
Reference == [resolver |-> 2, collector |-> "df", skipper |-> "none", manager |-> "classic", timing |-> "late", alone |-> FALSE]

\* The effective model of every POM as the descriptor reader sees it, for each
\* Resolver generation and, as the third row, for 1.9.27 without Maven. The collector has no influence on it. Of a relocated
\* POM only the target counts, with the coordinates of the POM where the
\* relocation leaves them out. It is read before the target can fail.
Read(session, w, id) ==
    LET d   == Descriptor(session, w, id)
        pom == IF id \in DOMAIN w.modules THEN w.modules[id] ELSE w.poms[id]
        to  == d.moved[1]
        status == IF d.broken THEN "broken" ELSE IF ~d.valid THEN "invalid" ELSE IF d.moved # <<>> THEN "moved" ELSE "ok"
    IN [status |-> status, deps |-> IF status = "ok" THEN d.deps ELSE <<>>, managed |-> IF status = "ok" THEN d.managed ELSE <<>>,
        target |-> IF status # "moved" THEN ""
                   ELSE (IF to.g = "" THEN pom.g ELSE to.g) \o ":" \o (IF to.a = "" THEN pom.a ELSE to.a)
                        \o ":" \o (IF to.ver = "" THEN pom.ver ELSE to.ver)]

ASSUME Wanted("predictions") => JsonSerialize("descriptors.json",
    [i \in DOMAIN Input.worlds |->
        [row \in 1..3 |->
            LET w == Input.worlds[i]
            IN [id \in DOMAIN w.poms \cup DOMAIN w.modules |->
                    Read([Reference EXCEPT !.resolver = IF row = 2 THEN 2 ELSE 1, !.alone = row = 3], w, id)]]])

ASSUME Wanted("predictions") => JsonSerialize("certificates.json",
    [i \in DOMAIN Input.worlds |->
        LET w       == Input.worlds[i]
            project == Effective(Reference, w, w.app, "project")
            flat    == Flat(Reference, w, project)
            r       == Resolve(Reference, flat)
        IN IF project.errors # {} \/ ModuleErrors(Reference, w) # {} THEN "not covered"
           ELSE IF r.status # "ok" \/ \E n \in DOMAIN r.dirty : r.dirty[n].loop THEN "not covered"
           ELSE Certified(flat, {r.artifacts[n].labels : n \in DOMAIN r.artifacts})])

\* A diagnostic: what the sessions look up and the world does not have. A world is complete if this is empty, or if it
\* names only what the repository does not have either. The result alone does not tell. A dependency without a POM that
\* loses its conflict changes nothing in it, and a missing parent or BOM is reported by the name of its consumer.
\* Every POM of the world is read, whether a session reaches it or not, because the observers read them all.
\* The first entry has the POMs, the second one the group:artifact:extension of ranges without metadata, with the range.
Lookups(session, w) ==
    LET project == Effective(session, w, w.app, "project")
        found   == IF project.errors # {} THEN [nodes |-> <<>>, errors |-> {}] ELSE Collected(session, Flat(session, w, project))
        ids     == DOMAIN w.poms \cup DOMAIN w.modules
        read    == [id \in ids |-> IF id \in DOMAIN w.modules THEN w.modules[id] ELSE w.poms[id]]
        targets == {Read(session, w, id).target : id \in ids} \ {""}
        above   == Above(session, w, w.app, "project")
                   \cup (UNION {Above(session, w, read[id], "descriptor") : id \in ids})
                   \cup (UNION {Above(session, w, read[id], "import") : id \in ids})
    IN <<(above \cup targets \cup Asked(found.nodes)) \ ids, Unlisted(found.errors)>>

ASSUME Wanted("lookups") => JsonSerialize("lookups.json",
    [i \in DOMAIN Input.worlds |->
        LET w    == Input.worlds[i]
            all  == {n \in DOMAIN Input.sessions : ~Same(Input.sessions[n], w)}
            \* A set, because TLC evaluates the entries of a function again at each use.
            each == {Lookups(Input.sessions[n], w) : n \in all}
        IN [poms |-> UNION {found[1] : found \in each}, metadata |-> UNION {found[2] : found \in each}]])

Init == done = TRUE
Next == UNCHANGED done
=============================================================================
