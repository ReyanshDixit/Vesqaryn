#!/bin/sh
set -eu
cd "$(dirname "$0")"
export CLANG_MODULE_CACHE_PATH="${TMPDIR:-/tmp}/vesqaryn-swift-$(id -u)"
swiftc -target x86_64-apple-macos14.0 -parse-as-library Desktop.swift -o desktop
mkdir -p Vesqaryn.app/Contents/MacOS
cp Info.plist Vesqaryn.app/Contents/
swiftc -target x86_64-apple-macos14.0 -parse-as-library Voice.swift -o Vesqaryn.app/Contents/MacOS/Voice
