#!/bin/sh
# Download the pinned tools into tools/dl, verify them and unpack them into
# tools/. A download that is already there is verified again and kept, so
# tools/dl can be cached. tla2tools.jar is not downloaded: see checks/vendor. The checksums are pinned here and not fetched.
# Usage: sh checks/fetch-tools.sh
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
mkdir -p "$root/tools/dl"
cd "$root/tools/dl"

# fetch FILE ALGORITHM CHECKSUM URL...: try each URL until one gives the file.
# curl waits and retries on HTTP 429 and 5xx.
fetch() {
    file=$1 sum=$2 expected=$3
    shift 3
    test -f "$file" && echo "$expected  $file" | "$sum" -c - && return
    for url in "$@"; do
        curl -sSfL --retry 5 --retry-delay 15 -o "$file.part" "$url" || continue
        if echo "$expected  $file.part" | "$sum" -c -; then
            mv "$file.part" "$file"
            return
        fi
        echo "$url is not the pinned $file" >&2
        rm "$file.part"
    done
    echo "Could not get the pinned $file" >&2
    exit 1
}

maven() {
    archive=apache-maven-$1-bin.tar.gz
    fetch "$archive" sha512sum "$2" \
        "https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/$1/$archive" \
        "https://archive.apache.org/dist/maven/maven-3/$1/binaries/$archive"
    test -d "../apache-maven-$1" || tar xzf "$archive" -C ..
}
maven 3.9.16 831a8591fe20c8243b1dbe7d71e3244f31d1665b0804b2e825e38cbbe5ce0cafb8338851f90780735568773e0a6cd07bbec107cda0b896b008b861075358b6f6
maven 3.10.3 7d3df2acfb4fd2a6e0e2bd19509e336484cc7c205e6c26bdba4cf5656a6513ee64d97e8de0350eb484b8e905c9b4b0058b9a14086293fed788599b593a3c16ff

# The checksum is the hexadecimal form of the integrity value that the npm
# registry publishes for this version.
fetch everystate-0.4.14.tgz sha512sum \
    d3bb11b2f82a899e0a1794a92d729b545406f01b5c553a331c5c7e96bb564a555c81e2850701ef68288010a348db39020d61e0a1a568b0bcad0be5adc50e6791 \
    https://registry.npmjs.org/everystate/-/everystate-0.4.14.tgz
mkdir -p ../everystate
tar xzf everystate-0.4.14.tgz -C ../everystate --strip-components=1

# v1.8.0 is a rolling pre-release: the file behind its URL changes with every
# rebuild. So the tested build is kept in checks/vendor. To update it, run
# checks/compare.py with the new build, then replace the file, its checksum
# and the evidence.
jar=$root/checks/vendor/tla2tools-2026.12.24.191811.jar
echo "704bd66f31a55be2ae09fa9cda863360711b1bbbb8b24a843911d2e467205cd0  $jar" | sha256sum -c -
cp "$jar" ../tla2tools.jar
