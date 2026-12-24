---
name: verify
description: Check the Maven resolution model. Use after any change to a .tla, .cfg, checks/ or corpus file, and before reporting work as done.
---

Run from the repository root. Download the pinned tools once with
`sh checks/fetch-tools.sh`, or point TLA_JAR, EVERYSTATE, MAVEN_3_9 and
MAVEN_3_10 at existing copies.

- Fast, about 20 minutes on two cores, also run by CI in shards: `sh checks/verify.sh fast`
- Full, needed for collection changes: `sh checks/verify.sh full`

Both stop at the first failure before the suite of worlds. The suite itself
runs to its end and is then reconciled. The full run includes the 5.6 million
world safety check on TLC only. A run without the TLC success message and the
last line of the reconciliation is incomplete.

Report the counts that the commands print, and name any check that you did
not run. When Maven and the model disagree, follow "From discrepancy to fix"
in AGENTS.md. Never copy observed output into an expected value.
