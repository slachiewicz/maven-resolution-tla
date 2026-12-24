#!/bin/sh
# Download the pinned tools into tools/ and verify the published checksums.
# Usage: sh checks/fetch-tools.sh
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
mkdir -p "$root/tools/dl"
cd "$root/tools/dl"
central=https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven
get() { curl -sSfL --retry 5 --retry-delay 15 -o "$1" "$2"; }

for version in 3.9.16 3.10.3; do
    archive=apache-maven-$version-bin.tar.gz
    test -d "../apache-maven-$version" && continue
    get "$archive" "$central/$version/$archive"
    get "$archive.sha512" "$central/$version/$archive.sha512"
    echo "$(cut -d' ' -f1 "$archive.sha512")  $archive" | sha512sum -c -
    tar xzf "$archive" -C ..
done

# npm pack does not run package scripts. The integrity value is the one that
# the registry publishes for this version.
everystate=0.4.14
integrity=07sRsvgqiZ4KF5SpLXKbVFQG8BtcVTozHFx+lrtWSlVcgeKFBwHvaCiAEKNI2zkCDWHgoaVosLytC+WtxQ5nkQ==
if ! test -d ../everystate; then
    npm pack --ignore-scripts "everystate@$everystate" >/dev/null
    test "$(openssl dgst -sha512 -binary "everystate-$everystate.tgz" | openssl base64 -A)" = "$integrity"
    mkdir ../everystate
    tar xzf "everystate-$everystate.tgz" -C ../everystate --strip-components=1
fi

# v1.8.0 is a rolling pre-release without a published checksum file. Record
# what was downloaded so that a result can be tied to a build.
test -f ../tla2tools.jar || get ../tla2tools.jar \
    https://github.com/tlaplus/tlaplus/releases/download/v1.8.0/tla2tools.jar
sha256sum ../tla2tools.jar
