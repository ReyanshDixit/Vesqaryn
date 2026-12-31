# Observation baseline · 2026-12-31

[Source 55ee51b](https://github.com/ReyanshDixit/Vesqaryn/commit/55ee51b60484dc169e27a48d7608de5b2f57c641). The local snapshot has reconstructed history. All 129 manifest entries verified. [Hosted baseline](https://github.com/ReyanshDixit/Vesqaryn/actions/runs/52827207654) passed Ubuntu, macOS, Windows and live-local. The Intel Mac sandbox ran `env -u NVIDIA_API_KEY sh check.sh` before edits. Python ran 95 tests, 80 passed, 14 skipped, one error. FixtureConcurrency.test_idle_preconnect_does_not_block_navigation failed with PermissionError on loopback bind. The script exited before Node and native tests.

[Controller evidence](../controllers/README.md) covers real disposable browser and terminal sessions. [Hardware probes](../native/README.md) distinguish mock desktop policy from blocked microphone, unlocked AX input and OCR. [Provider evidence](../verification/C/verification.md) does not qualify authenticated NVIDIA or user-owned sessions. Existing Live used a scoped window while pilot offered a full display. Missing guarantees included image isolation in pilot, portable observation expiry, pixel geometry and a readable bounded AX hierarchy. Release remains NO-GO.

## Local candidate transcript excerpt

The following checks ran on the local implementation. The draft documentation commit alone cannot reproduce these candidate tests. Repeat on the source commit before acceptance.

```text
python3 -m unittest discover -s tests -v
Ran 102 tests in 18.492s
FAILED (errors=1, skipped=14)
test_idle_preconnect_does_not_block_navigation
PermissionError: [Errno 1] Operation not permitted

node --test tests/browser.test.mjs
pass 3
fail 0
skipped 3

sh native/build.sh && sh native/test.sh
desktop: Mach-O 64-bit executable x86_64
Vesqaryn.app/Contents/MacOS/Voice: Mach-O 64-bit executable x86_64
Info.plist: OK
PCM meter checks passed (synthetic samples only, no transcription)
Speech command and permission gate checks passed
Window geometry and PNG checks passed (synthetic coordinates and pixels only)
```

[Preflight](preflight.json) recorded the unlocked-session and permission blockers. Replay with `printf '%s\n' '{"op":"ax_preflight"}' | native/desktop`. No screenshot, transcript or remote response is claimed.
