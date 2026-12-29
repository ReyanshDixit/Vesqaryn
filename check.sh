#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 -V
node -v
uname -sm
python3 -m compileall -q ./*.py tests
python3 -m unittest discover -s tests -v
node --check browser.mjs
node --test tests/browser.test.mjs
if [ "$(uname -sm)" = 'Darwin x86_64' ]; then
  sw_vers
  swiftc --version
  sh native/build.sh
  sh native/test.sh
fi
python3 bench.py
