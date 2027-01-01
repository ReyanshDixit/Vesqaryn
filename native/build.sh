#!/bin/sh
set -eu
cd "$(dirname "$0")"
export CLANG_MODULE_CACHE_PATH="${TMPDIR:-/tmp}/vesqaryn-swift-$(id -u)"
arch=${VESQ_ARCH:-$(uname -m)}
case "$arch" in x86_64|arm64) ;; *) echo "Unsupported Mac architecture" >&2; exit 1;; esac
out=${VESQ_OUT:-.}
mkdir -p "$out/Vesqaryn.app/Contents/MacOS"
cp Info.plist "$out/Vesqaryn.app/Contents/"
swiftc -target "$arch-apple-macos14.0" -parse-as-library SpeechGate.swift Voice.swift -o "$out/Vesqaryn.app/Contents/MacOS/Voice"
swiftc -target "$arch-apple-macos14.0" -parse-as-library Desktop.swift WindowCapture.swift -o "$out/desktop"
swiftc -target "$arch-apple-macos14.0" -parse-as-library Launch.swift -o "$out/Vesqaryn.app/Contents/MacOS/Launch"
