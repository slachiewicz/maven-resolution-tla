#!/bin/sh
# Usage: sh checks/verify.sh models|fast|full
# models checks the models, the version order and the checks themselves. fast
# adds the fast suite of checks/shards.py, and full the full one, the original
# matrix and MC_exhaustive. The suites come last, because a mismatch there does
# not say anything about the other steps. CI runs the same suites in shards.
# Tools come from checks/fetch-tools.sh or from TLA_JAR, EVERYSTATE,
# MAVEN_3_9 and MAVEN_3_10.
set -eu
cd "$(dirname "$0")/.."
export TLA_JAR="${TLA_JAR:-$PWD/tools/tla2tools.jar}"
export EVERYSTATE="${EVERYSTATE:-$PWD/tools/everystate/native/linux-x64/everystate}"
export MAVEN_3_9="${MAVEN_3_9:-$PWD/tools/apache-maven-3.9.16}"
export MAVEN_3_10="${MAVEN_3_10:-$PWD/tools/apache-maven-3.10.3}"
unset REPLAY_CASE
models() {
    python3 checks/compare.py
    python3 checks/mutations.py
    python3 checks/test_shards.py
    python3 checks/test_lookups.py
    python3 checks/test_real.py
    python3 checks/test_real_grafts.py
    python3 checks/versions.py
}
# The reports decide, not the exit code of the run. A run that crashes leaves
# none.
suite() {
    reports=$(mktemp -d)
    python3 checks/shards.py run "$1" "$reports" || echo "The $1 suite reported a problem, see below"
    python3 checks/shards.py reconcile "$1" "$reports"
}
case "${1:-}" in
    models) models ;;
    fast) models; suite fast ;;
    full)
        models
        sh checks/matrix.sh "$MAVEN_3_9" "$MAVEN_3_10"
        java -XX:+UseParallelGC -Xmx4g -cp "$TLA_JAR" tlc2.TLC -workers auto \
            -config MC_exhaustive.cfg MC_exhaustive.tla
        suite full
        ;;
    *) echo "Usage: sh checks/verify.sh models|fast|full" >&2; exit 2 ;;
esac
