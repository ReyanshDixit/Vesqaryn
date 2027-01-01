#!/bin/sh
set -eu
cd "$(dirname "$0")"
for binary in desktop Vesqaryn.app/Contents/MacOS/Voice; do
    test -x "$binary"
    file "$binary" | grep "Mach-O 64-bit executable $(uname -m)"
done
plutil -lint Info.plist
echo '{"op":"click","x":1,"y":1}' | ./desktop | grep observation_required
echo '{"op":"shell"}' | ./desktop | grep unknown_action
echo 'invalid' | ./desktop | grep invalid_or_unavailable
echo '{"op":"health"}' | ./desktop | python3 -c 'import json,sys; d=json.load(sys.stdin); print({k:d[k] for k in ("ok","error","screenRecording","accessibility") if k in d})'
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export CLANG_MODULE_CACHE_PATH="${TMPDIR:-/tmp}/vesqaryn-swift-$(id -u)"
swiftc -target "$(uname -m)-apple-macos14.0" -parse-as-library SpeechGate.swift speech_test.swift -o "$tmp/speech"
"$tmp/speech"
swiftc -target "$(uname -m)-apple-macos14.0" -parse-as-library WindowCapture.swift geometry_test.swift -o "$tmp/geometry"
"$tmp/geometry"
swiftc -target "$(uname -m)-apple-macos14.0" -parse-as-library -D APPLICATION_POLICY_TEST Desktop.swift WindowCapture.swift application_test.swift -o "$tmp/application"
"$tmp/application"
case "$(uname -m)" in
  arm64) other=x86_64 ;;
  x86_64) other=arm64 ;;
  *) exit 1 ;;
esac
VESQ_ARCH="$other" VESQ_OUT="$tmp/cross" sh build.sh
for binary in desktop Vesqaryn.app/Contents/MacOS/Voice; do
    file "$tmp/cross/$binary" | grep "Mach-O 64-bit executable $other"
done
