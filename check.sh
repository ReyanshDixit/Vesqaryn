#!/bin/sh
set -eu
cd "$(dirname "$0")"
# Explicit hardware checks can access devices or a paid service. Never auto-enable.
# The default invocation below remains the complete original regression suite.
case "${VESQ_VERIFY:-}" in
  LOCAL) exec sh tests/accept_local.sh ;;
  A) exec sh tests/verify_a.sh ;;
  B)
    if [ "$(uname -s)" = Darwin ]; then sh native/build.sh; fi
    exec python3 -m unittest discover -s tests -p verify_b.py -v ;;
  C) exec python3 -m unittest discover -s tests -p verify_c.py -v ;;
  D) exec sh tests/run_live_browser.sh ;;
  "") ;;
  *) echo "Unknown verification branch" >&2; exit 2 ;;
esac
python3 -V
node -v
uname -sm
python3 -m compileall -q ./*.py tests
python3 -m unittest discover -s tests -v
node --check browser.mjs
node --test tests/browser.test.mjs
if [ "$(uname -s)" = 'Darwin' ]; then
  sw_vers
  swiftc --version
  sh native/build.sh
  sh native/test.sh
fi
python3 bench.py
