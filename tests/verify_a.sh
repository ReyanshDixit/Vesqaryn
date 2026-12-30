#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export CLANG_MODULE_CACHE_PATH="${TMPDIR:-/tmp}/vesqaryn-swift-$(id -u)"
sed '/^@main struct Voice:/,$d' native/Voice.swift > "$tmp/Session.swift"
grep -q 'final class Session:' "$tmp/Session.swift"
swiftc -target "$(uname -m)-apple-macos14.0" -parse-as-library \
  "$tmp/Session.swift" native/SpeechGate.swift tests/verify_a.swift \
  -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker native/Info.plist \
  -o "$tmp/TestMicrophone"
export SOURCE_FINGERPRINT="$(cat native/Voice.swift native/SpeechGate.swift tests/verify_a.swift tests/verify_a.sh | shasum -a 256 | cut -d' ' -f1)"
export TREE_REVISION="$(git rev-parse HEAD:native)"
mkdir -p docs/native
result=0
"$tmp/TestMicrophone" > "$tmp/trace.json" || result=$?
python3 -m json.tool "$tmp/trace.json" > "$tmp/validated.json"
mv "$tmp/validated.json" docs/native/A.json
cat docs/native/A.json
exit "$result"
