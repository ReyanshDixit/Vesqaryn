#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export CLANG_MODULE_CACHE_PATH="${TMPDIR:-/tmp}/vesqaryn-swift-$(id -u)"
# Keep Session and Listener. Remove only the SwiftUI entry point. Count samples
# at the real audio tap. Never supply samples or transcripts to the listener.
sed '/^@main struct Voice:/,$d' native/Voice.swift > "$tmp/Session.swift"
grep -q 'final class Session:' "$tmp/Session.swift"
test "$(grep -c 'r.append(buffer)' native/SpeechGate.swift)" -eq 1
sed 's/r.append(buffer)/Capture.shared.observe(buffer); r.append(buffer)/' native/SpeechGate.swift > "$tmp/SpeechGate.swift"
swiftc -target "$(uname -m)-apple-macos14.0" -parse-as-library \
  "$tmp/Session.swift" "$tmp/SpeechGate.swift" tests/verify_a.swift \
  -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker native/Info.plist \
  -o "$tmp/TestMicrophone"
export SOURCE_FINGERPRINT="$(cat native/Voice.swift native/SpeechGate.swift tests/verify_a.swift tests/verify_a.sh | shasum -a 256 | cut -d' ' -f1)"
export TREE_REVISION="$(git rev-parse HEAD:native)"
mkdir -p docs/verification/A
result=0
"$tmp/TestMicrophone" > "$tmp/trace.json" || result=$?
python3 -m json.tool "$tmp/trace.json" > "$tmp/validated.json"
mv "$tmp/validated.json" docs/verification/A/trace.json
cat docs/verification/A/trace.json
exit "$result"
