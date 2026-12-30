#!/bin/sh
# Usage: sh tests/run_live_browser.sh /path/to/chrome-or-chrome-headless-shell
set -eu
cd "$(dirname "$0")/.."
browser=${1:-google-chrome}
if [ "$#" -eq 0 ] && [ "$(uname -s)" = Darwin ]; then
    for candidate in "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
        "$HOME"/Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell \
        "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"; do
        if [ -x "$candidate" ]; then browser=$candidate; break; fi
    done
fi
printf 'Branch D isolated browser: %s\n' "${browser##*/}"
profile=$(mktemp -d)
cleanup() {
    if [ -n "${pid:-}" ]; then
        kill "$pid" 2>/dev/null || true
        wait "$pid" || true
    fi
    rm -rf "$profile"
}
trap cleanup EXIT
trap 'exit 1' INT TERM
env -i HOME="$profile" PATH="$PATH" "$browser" --headless --disable-background-networking \
    --disable-sync --disable-extensions --no-first-run --user-data-dir="$profile" \
    --remote-debugging-address=127.0.0.1 --remote-debugging-port=0 about:blank \
    >"$profile/log" 2>&1 &
pid=$!
count=0
while [ ! -s "$profile/DevToolsActivePort" ]; do
    if ! kill -0 "$pid" 2>/dev/null || [ "$count" -ge 100 ]; then
        echo "Invariant D0 failed: no isolated Chromium CDP port" >&2
        exit 1
    fi
    sleep .1
    count=$((count+1))
done
port=$(head -n1 "$profile/DevToolsActivePort")
VESQ_TEST_CDP="http://127.0.0.1:$port" python3 -m unittest discover -s tests -p test_live_browser.py -v
