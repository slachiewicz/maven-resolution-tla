#!/bin/sh
# Usage: sh checks/matrix.sh /opt/apache-maven-3.9.16 /opt/apache-maven-3.10.3
set -eu
if [ "$#" -ne 2 ]; then
    echo "Expected Maven 3.9.16 and 3.10.3 installation directories, in that order" >&2
    exit 2
fi
verify_pair() {
    version=$("$1/bin/mvn" -B -v)
    case "$version" in
        "Apache Maven $2 "*) ;;
        *) echo "Expected Maven $2 at $1, got $version" >&2; exit 1 ;;
    esac
    test -f "$1/lib/maven-resolver-impl-$3.jar" || {
        echo "Expected Resolver $3 at $1" >&2
        exit 1
    }
}
verify_pair "$1" 3.9.16 1.9.27
verify_pair "$2" 3.10.3 2.0.27
python3 checks/mutations.py
for home in "$@"; do
    MAVEN_HOME="$home" python3 checks/check.py
done
