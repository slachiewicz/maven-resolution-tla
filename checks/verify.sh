#!/bin/sh
# Usage: sh checks/verify.sh fast|full
# Tools come from checks/fetch-tools.sh or from TLA_JAR, EVERYSTATE,
# MAVEN_3_9 and MAVEN_3_10.
set -eu
cd "$(dirname "$0")/.."
export TLA_JAR="${TLA_JAR:-$PWD/tools/tla2tools.jar}"
export EVERYSTATE="${EVERYSTATE:-$PWD/tools/everystate/native/linux-x64/everystate}"
export MAVEN_3_9="${MAVEN_3_9:-$PWD/tools/apache-maven-3.9.16}"
export MAVEN_3_10="${MAVEN_3_10:-$PWD/tools/apache-maven-3.10.3}"
unset REPLAY_CASE
case "${1:-}" in
    fast)
        python3 checks/compare.py
        python3 checks/mutations.py
        python3 checks/corpus.py --modes default
        python3 checks/versions.py
        python3 checks/corpus.py --modes default --generated 300 --seed 1
        python3 checks/corpus.py --modes default --generated 150 --seed 1 --kind rich
        python3 checks/corpus.py --modes default --generated 150 --seed 1 --kind layered
        python3 checks/corpus.py --modes default --generated 150 --seed 1 --kind raw
        python3 checks/corpus.py --modes default --generated 150 --seed 1 --kind managed
        ;;
    full)
        python3 checks/compare.py
        sh checks/matrix.sh "$MAVEN_3_9" "$MAVEN_3_10"
        python3 checks/corpus.py
        python3 checks/versions.py
        python3 checks/corpus.py --generated 1500 --seed 2
        python3 checks/corpus.py --generated 500 --seed 3 --kind rich
        python3 checks/corpus.py --generated 500 --seed 1 --kind layered
        python3 checks/corpus.py --generated 500 --seed 1 --kind raw
        python3 checks/corpus.py --generated 500 --seed 1 --kind managed
        java -XX:+UseParallelGC -Xmx4g -cp "$TLA_JAR" tlc2.TLC -workers auto \
            -config MC_exhaustive.cfg MC_exhaustive.tla
        ;;
    *) echo "Usage: sh checks/verify.sh fast|full" >&2; exit 2 ;;
esac
