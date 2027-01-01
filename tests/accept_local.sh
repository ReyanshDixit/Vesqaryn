#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")/.."
if [ "$(uname -s)" != Darwin ] || ! [ -t 0 ] || ! [ -t 1 ]; then
    echo "BLOCKED · interactive unlocked macOS console required" >&2
    exit 1
fi
unset VESQ_TEST_CDP VESQ_TEST_MODEL VESQ_TEST_IMAGE VESQ_TEST_MCP VESQ_CDP VESQ_EDITOR VESQ_PHYSICAL_MIC
source=$(git rev-parse HEAD)
run=$(mktemp -d "${TMPDIR:-/tmp}/vesq-accept.XXXXXXXX")
printf 'Private evidence directory %s\n' "$run"
git clone --quiet --no-local --no-checkout . "$run/checkout"
cd "$run/checkout"
git checkout --quiet --detach "$source"
test "$(git rev-parse HEAD)" = "$source"
shasum -a 256 -c SHA256SUMS > "$run/integrity.log"
export VESQ_HOME="$run/store"
mkdir "$VESQ_HOME"
{
    git rev-parse HEAD
    sw_vers
    uname -sm
    python3 -V
    node -v
    swiftc --version
    xcrun --show-sdk-version
} > "$run/environment.txt"
VESQ_VERIFY='' sh check.sh >"$run/regression.log" 2>&1 || { echo "Regression failed. Inspect regression.log"; exit 1; }
python3 v.py repo demo >"$run/review.json"
ask() {
    printf '%s\nType %s to consent, Enter to leave blocked. ' "$1" "$2"
    IFS= read -r reply && [ "$reply" = "$2" ]
}
status=0
record() {
    printf '%s %s\n' "$1" "$2" | tee -a "$run/verdicts.txt"
    if [ "$2" != live-verified ]; then status=1; fi
}
if ask "Play a known phrase, listen through the built-in mic and check the draft locally in a quiet room?" mic &&
    VESQ_PHYSICAL_MIC=isolated VESQ_VERIFY=A sh check.sh; then
    record microphone live-verified
else
    record microphone blocked
fi
if ask "Close unrelated windows. Open a disposable TextEdit fixture and enable local AX, OCR and individually approved test inputs?" editor; then
    printf '%s\n' '{"disposable_target":true,"live_apps":["com.apple.TextEdit"],"service_caps":["desktop"]}' > "$VESQ_HOME/config.json"
    python3 -c 'import sys;sys.stdout.write("\n".join(["Hello World"]*32))' > "$run/fixture.txt"
    open -b com.apple.TextEdit "$run/fixture.txt"
    echo 'Make fewer than 20 lines visible. Move caret to end. Return to Terminal.'
    if VESQ_EDITOR=isolated VESQ_VERIFY=B sh check.sh; then record editor live-verified; else record editor blocked; fi
else
    record editor blocked
fi
if ask "Run isolated headless Chromium against local fixtures?" browser &&
    VESQ_VERIFY=D sh check.sh > "$run/browser.log" 2>&1; then
    record browser live-verified
else
    record browser blocked
fi
echo 'Keep the evidence private. Close the fixture without saving. Remove the printed directory after review.'
exit "$status"
