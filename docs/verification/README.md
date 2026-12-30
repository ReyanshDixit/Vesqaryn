# Live acceptance evidence · 2026-12-30

Production NO-GO. The scope here is the four qualification paths on feature/live-pilot. The application, permission gates, RPC and journal code are unchanged from df4ab56ebe8f6a26b90fd66d1303428566482363. [Independent critic](critic.md) · [Matrix](../matrix.md) · [Regression excerpt](regression.txt).

Use a clean disposable checkout at the evidence commit. Verification writes the latest JSON in each branch directory. Archive it before another run. The recorded source identifiers are the native Git tree plus instrumented-source digest for A, the source-map digest in verify_b.py for B, the model_router.py blob for C and the tested commit plus local file hashes for D. Trace IDs and timing vary. Compare the assertions and effects across replays.

| Branch | Command | Evidence and independent review | Acceptance |
|---|---|---|---|
| A | `VESQ_VERIFY=A sh check.sh` | [Device trace](A/trace.json) · [V1](A/verification.md) | Blocked, exit 1. Zero frames. [Physical replay](#physical-replay) requires isolation. |
| B | `VESQ_VERIFY=B sh check.sh` | [Health](B/health.json) · [Vision](B/vision.json) · [Mock](B/mock.json) · [V2](B/verification.md) | Live blocked, exit 1. Mock-verified only. [Manual promotion procedure](B/README.md). |
| C | `VESQ_VERIFY=C sh check.sh` | [Transport and journal](C/trace.json) · [V1](C/verification.md) | Blocked, exit 1. Requires NVIDIA service access and a permitted credential. |
| D | `VESQ_VERIFY=D sh check.sh` | [Mac](D/local.json) · [Ubuntu Chrome](D/chromium.json) · [V2](D/verification.md) | Mac launch blocked, exit 1. Linux Chrome live-verified via existing CI CDP step. |

## Physical replay

Only in an unlocked, quiet, isolated Intel Mac session with a built-in microphone and audible speakers, run `VESQ_PHYSICAL_MIC=isolated VESQ_VERIFY=A sh check.sh`. This consents to local microphone use for the bounded phrase test. Review microphone and Speech Recognition prompts. The local Samantha voice plays a test phrase after the actual listener starts. Capture instrumentation counts frames in memory without exporting audio. Success requires a stable stream, matching final draft, no execution and a stopped listener. The instrumented executable can have a different TCC identity from the app. No transcript fixture can qualify.

## Provider replay

The C probe may consume credits. It uses the Live service/account query without interaction, then only the NVIDIA_API_KEY environment variable if needed. Never put credentials in a command, file or report. The test routes v.cli provider test through a temporary home to the pinned HTTPS endpoint. A request-method call is distinct from service receipt. Require one request, HTTP 200 and a decoded connected result, the recorded credential source, unchanged journal counts and passing leak checks. A successful environment run cannot qualify a Keychain read. Never infer that the macOS app has access from a terminal result.

## Regression and browser replay

Run `sh check.sh` for the original full regression. No new default hardware requests are enabled. Local regression returned zero with the existing conditional skips listed in regression.txt. The negative health check in that suite cannot satisfy the live gate. The explicit B gate fails on this machine.

Use Node 24, Python 3.14 and google-chrome on PATH on a Linux test host. D launches a private temporary profile and serves only a loopback fixture. Save the two VESQ_D_TRACE lines. The existing [CI step](https://github.com/ReyanshDixit/Vesqaryn/actions/runs/52735556588/job/163215644512) calls the same Python cases from the Node wrapper and also tests the broader browser adapter. The initial discovery step without CDP skips the fixtures. The dedicated step executed them, including four Python cases inside one of four Node tests. Do not add these overlapping counts. The snapshots retain the visible fixture buttons and observation hashes. No personal tabs, CDP session secrets or full HTML are required.
