# Acceptance matrix · NO-GO

[Scoped observation](perception/README.md) has synthetic geometry and policy coverage. Unlocked desktop and remote vision remain blocked.

## Combined five-layer candidate · 2027-01-01

The integration branch combines scoped perception, desktop input, native voice/permissions, bounded model runtime and scoped MCP/workspace/repository workflows. Both source branches' independent hosted checks passed; [combined Linux check results](verification/workflows/integration.json) are separate evidence.

| Layer | Implemented and tested paths | Remaining qualification |
|---|---|---|
| 1 Scope and perception | Scoped AX/geometry, local Vision, minimized evidence and explicit image sharing | Physical unlocked OCR, Retina/mixed-DPI, protected target and stale observation transitions |
| 2 Control | Scoped native launch/input, one-action review, verified browser fixtures and cancellation | Physical typing/readback, live focus change and takeover, hardware coverage |
| 3 Voice/onboarding | First-use permission guidance, local speech logic, speech/geometry native suites | Physical mic RMS/transcript and cleanup, revoke/deny on hardware, signing/notarization |
| 4 Model runtime | Strict schema, bounded replanning, endpoint/token/cost guards and journal | Authenticated NVIDIA completion plus verified task; no unapproved paid calls |
| 5 Tools/workflows | Scoped MCP local JSON/SSE, fixture Git repair, workspace grants | External OAuth, authorized GitHub account read, Docker stdio lifecycle and model-driven repo task |

Production remains **NO-GO**. The scripted repository exercise is not an autonomous model-driven GitHub workflow. No personal accounts, screenshots, audio, credentials or paid provider calls are included. Run the hardware acceptance procedure from [the local qualification guide](extensions.md#local-qualification).

## Target controller update

[Decision, commands and release evidence](controllers/README.md) supersede the earlier terminal, browser and transport rows for the scoped cases exercised in [Linux job 163322841667](controllers/hosted.txt). Docker persistence, async polling, nested browser reads, selection and loopback TLS are live-verified on the hosted fixtures. Desktop policy is mock-verified. Unlocked desktop, physical audio, Keychain and live provider qualification remain blocked. The controller service is opt-in.

## Live qualification · 2026-12-30

[Replay commands and evidence](verification/README.md) supersede older results for the four paths below. GO requires live results. A mock pass never promotes a hardware row.

| Path | State | Acceptance boundary |
|---|---|---|
| A · Physical speech to draft | Blocked | [CoreAudio](verification/A/trace.json) exposed no input. No captured samples, draft or review assertion. |
| B · Scoped OCR and keyboard | Blocked | [Native health](verification/B/health.json) returned inactive_or_locked. [Synthetic Vision](verification/B/vision.json) failed with OSStatus -6662. No real window capture or keystrokes. |
| B · Simulated desktop pipeline | Mock-verified | [PBM frames and event trace](verification/B/mock.json) show three approved operations, caret movement, 12 calls and final ABC. [Boundary](verification/B/verification.md). |
| C · Credential and NVIDIA completion | Blocked | [CLI trace](verification/C/trace.json) used the allowlisted environment after an unavailable Keychain query. DNS failed before TLS. No completion. Journal and scan gates passed for this failure. |
| D · Dedicated Chromium | Live-verified on Ubuntu | [Browser evidence](verification/D/chromium.json) binds one approved click to a plan revision, confirms Count 1 and rejects stale input with zero dispatches. [Local Mac launch](verification/D/local.json) remains blocked. |

## Current platform and model changes

[Current test output](platform-checks.txt) supersedes the historical counts below. Run sh check.sh from the checkout. The comparison sources are linked in the [updated review](reference.md#current-comparison-pass).

|Capability|Acceptance and evidence|Status|
|---|---|---|
|[Model JSON](../planner.py)|[Provider cases](../tests/test_provider.py) accept one complete plan with optional think block or JSON fence. Reject ambiguous, duplicate, partial, oversized or non-plan replies.|Partial. Core rejection tests pass. Original raw response was unavailable.|
|[NVIDIA and local profiles](../profiles.py)|[Switch presets and retain policy](../tests/test_profiles.py), [reject missing credentials and run original user command](../tests/test_operator.py). No key in stored profile.|Verified for local configuration. [Live NVIDIA request blocked](verification/C/trace.json).|
|[Interactive loop](../pilot.py)|[Binding tests](../tests/test_pilot.py) reject stale targets, out-of-scope tools, changed paths, stopped and paused sessions. Operate a real app and verify an independent result next.|Partial. No live visual model task.|
|[App launch and input](../platforms.py)|[Policy tests](../tests/test_platforms.py) reject alias escapes, cancellation and changed contexts. Launch a trusted editor and prove foreground, input and takeover on each OS.|Partial. [Mock-verified input loop](verification/B/mock.json), live desktop blocked.|
|[Windows pipe transport](../channel.py)|[Protocol tests](../tests/test_transport.py) reject wrong tickets and oversize requests. Test Windows ACLs and cancellation on Windows.|Partial. Anonymous pipes exercised on Mac.|
|[Semantic browser](../browser.mjs)|[Node tests](../tests/browser.test.mjs) assert observation-bound selectors. Live Chromium must reject stale and purchase controls and prove changes.|Live-verified on [dedicated Linux Chrome](verification/D/verification.md). Mac blocked.|
|[Mac build](../native/build.sh)|Build both architectures, inspect binaries with file, run native refusal tests.|Verified compilation for x86_64 and arm64. Only Intel ran refusal tests.|
|[Hosted qualification](../.github/workflows/ci.yml)|Require green macOS, Windows and Linux jobs plus dedicated Chromium round trip and independent desktop tests.|Untested until hosted results and hardware evidence are available.|

## Earlier release baseline and continuing gaps

The baseline is the immutable [NOCA source and issue review](reference.md). Each reference below points to that commit or to a Vesqaryn extension. [Recorded output](checks.txt) is from sh check.sh on the Intel host. Verified applies only to the narrow assertion in a row. Partial means there is executable code but a broader criterion remains open. Untested means no qualifying live result. Unsupported means no implementation.

|Stage and basis|Implementation and dependency|Acceptance and evidence|Status and gap|
|---|---|---|---|
|1 [Operator][cli]|[CLI](../v.py), Python|[test_cli](../tests/test_channel.py) persists a plan across processes, rotates a paused approval, checks redacted events and full result|Verified for compact JSON lifecycle. Separate human text formatting absent|
|1 [Inspection][cli]|list, tui, doctor|Open two shells with one home. Pause a task and see state change in one refresh|Untested interactive view|
|1 [Planning][agent]|[Schema](../planner.py), graphlib|[test_dependencies_and_limits](../tests/test_journal.py) rejects cycles, duplicates, missing edges, over-budget steps and denied capabilities|Verified for these rejection paths|
|1 [Scheduling][agent]|[Journal](../journal.py), SQLite and flock|[test_conflicts_and_parallel_reads](../tests/test_journal.py) checks batches of two then one and serialized writes|Verified within one store. Separate homes cannot share a target safely|
|1 [Assessment][agent]|[Local executor](../target.py)|[test_real_write_read_and_system](../tests/test_journal.py) checks platform, exact read-back, duplicate refusal and no overwrite|Verified for local operations. No general visual assessor|
|1 [Questions and revisions][agent]|[Task control](../journal.py)|[test_question and correction test](../tests/test_journal.py) retain answer, preserve prior evidence, reject stale config and arguments|Partial. Answers do not drive automatic replanning|
|1 [Durability][controllers]|[Journal](../journal.py)|[Crash test](../tests/test_journal.py) exits a real process after commit, then expects one dispatch, one row and uncertain state|Verified for a local write. Target restart and distributed reconciliation untested|
|2 [Provider routing][arch]|[Planner](../planner.py), compatible HTTP server|[test_live_model](../tests/test_channel.py) must execute one host-only plan on each provider. Reject malformed plans and hallucinated success|Partial. Local connection blocked, no paid provider tested. No managed gateway or separate safety service|
|2 [Direct control][arch]|[Lite](../v.py)|Run lite system with info. Match local machine type in evidence|Verified on x86_64. No remote Lite API|
|2 [Controller protocol][controllers]|[Private child](../channel.py), socketpair|[test_negative_wire and test_child](../tests/test_channel.py) reject bad token/version, run discovery and deny nested scope|Partial. One-shot v1 local channel, no HTTPS daemon, remote lifecycle or persistent sandbox|
|2 [Skills and MCP][agent]|[Extensions](../extensions.py)|[Scope and echo tests](../tests/test_extensions.py) require tool allowlist, exact arguments and observed echo|[Live loopback JSON and single-event SSE](../tests/test_mcp_transport.py). External servers, Docker stdio and OAuth flows blocked. No dynamic packages|
|2 [Terminal][guard]|[Docker runner](../extensions.py), digest-pinned Linux image|[Process and boundary tests](../tests/test_extensions.py) check exit, streams, timeout, cancellation, allowed write, traversal and symlink rejection|Partial. Stream tests passed. Container boundary skipped. No host fallback or shared shell|
|3 [Intel target][mac]|[Build](../native/build.sh), Swift and Apple frameworks|[Native tests](../native/test.sh) require both Mach-O x86_64 binaries and valid plist|Verified compilation on one machine. No installer validation|
|3 [Desktop][controllers]|[Swift](../native/Desktop.swift), Aqua|[Negative checks](checks.txt) refuse missing context, invalid op and malformed input. Repeat locked, unlocked and after revocation|Partial. inactive_or_locked observed, no intentional lock transition tested|
|3 [Display and input][controllers]|[ScreenCaptureKit and CGEvent](../native/Desktop.swift)|Capture two differently scaled displays, move, drag, scroll, click, enter text, verify each with fresh image and check manual takeover|Untested. Capture via raw helper only. Focus fingerprint incomplete, no takeover guarantee|
|3 [Chrome][browser]|[CDP](../browser.mjs), Node 24|[Browser tests](../tests/browser.test.mjs) reject unsafe endpoints and selectors. Live test requires open, read, fill, click, stale rejection, scroll, navigation and close|Live-verified in [dedicated Linux Chrome](verification/D/chromium.json). No Safari or personal session qualification|
|3 [Transfer][agent]|File and download management|Require explicit destination, overwrite rejection, digest and cleanup on interrupted upload/download|Unsupported. Keep downloads disabled|
|4 [Speech extension](../MASTER_PROMPT.md)|[Voice](../native/Voice.swift), Apple Speech|Deny permission, verify typed path. Enable and watch menu bar, background the app, revoke, verify capture closes and no task auto-starts|[Blocked on hardware](verification/A/trace.json). Locale-dependent on-device recognition only|
|4 [Correction extension](../MASTER_PROMPT.md)|[Voice](../native/Voice.swift) and journal|During pending browser approval dictate a replacement, confirm it, reject old challenge, verify new page and zero old effects|Untested. No end-to-end speech/browser run or automatic in-flight correction|
|4 [Interruption extension](../MASTER_PROMPT.md)|Spoken controls, playback, automatic takeover|Noise, accents, silence, dropped input, repeat stop, barge-in and manual intervention must never authorize a task or leave buttons held|Unsupported beyond visible buttons and draft review. No independent VAD, TTS or spoken emergency stop|
|5 [Performance](../bench.py)|[25-sample run](checks.txt)|Local preview targets p95 below 1.5 s for doctor and 100 ms for warm host task|Verified on recorded run only. No network, voice, model or comparative NOCA latency data|
|5 [Release](operations.md)|CI and operator procedure|Fresh install, signed/notarized binaries, rollback, permission/privacy review, clean uninstall and all live rows must pass|Unsupported distribution. Source preview only|

[cli]: https://github.com/NVIDIA/NOCA/blob/0807956d52a0da2664259973ceb5d1e9122dd00f/docs/cli/README.md
[agent]: https://github.com/NVIDIA/NOCA/blob/0807956d52a0da2664259973ceb5d1e9122dd00f/agent/docs/architecture.md
[controllers]: https://github.com/NVIDIA/NOCA/blob/0807956d52a0da2664259973ceb5d1e9122dd00f/docs/controllers.md
[arch]: https://github.com/NVIDIA/NOCA/blob/0807956d52a0da2664259973ceb5d1e9122dd00f/docs/architecture.md
[guard]: https://github.com/NVIDIA/NOCA/blob/0807956d52a0da2664259973ceb5d1e9122dd00f/agent/src/noca_agent/_write_guard.py
[mac]: https://github.com/NVIDIA/NOCA/blob/0807956d52a0da2664259973ceb5d1e9122dd00f/controllers/README.md
[browser]: https://github.com/NVIDIA/NOCA/blob/0807956d52a0da2664259973ceb5d1e9122dd00f/controllers/docs/browser.md

### Hosted evidence after the local run

On [9b37e44](https://github.com/ReyanshDixit/Vesqaryn/actions/runs/52604853191), [Linux](https://github.com/ReyanshDixit/Vesqaryn/actions/runs/52604853191/job/162779946211) passed all three Node tests against a fresh headless Chrome instance, including a local page, selector-free controls, blocked password and purchase actions, stale observations, navigation and cleanup. The [macOS arm64 job](https://github.com/ReyanshDixit/Vesqaryn/actions/runs/52604853191/job/162779907356) built both binaries and ran refusal checks. [Windows](https://github.com/ReyanshDixit/Vesqaryn/actions/runs/52604853191/job/162779840647) failed private store validation. The [first Windows repair](https://github.com/ReyanshDixit/Vesqaryn/actions/runs/52605217010/job/162781069367) also failed. Check the current commit's workflow for subsequent results. These runner tests do not cover real accounts or live desktop control.

On [7b6b10b](https://github.com/ReyanshDixit/Vesqaryn/actions/runs/52605873676), [live Linux integration](https://github.com/ReyanshDixit/Vesqaryn/actions/runs/52605873676/job/162783321634) passed the BusyBox write, read-only, traversal and symlink checks in 4.437 s. Ollama 0.13.5 with qwen3:0.6b (7df6b6e09427) proposed an actual host information plan and the journal executed it in the live-model test (9.396 s). The [Chrome test](https://github.com/ReyanshDixit/Vesqaryn/actions/runs/52605873676/job/162783322339) passed again. [Windows](https://github.com/ReyanshDixit/Vesqaryn/actions/runs/52605873676/job/162783322524) progressed through ACL validation and exposed a leaked SQLite note handle on cleanup. The follow-up closes the connection explicitly after commit or rollback. None of these tests validates desktop input from a model on a logged-in user's machine.

[Windows on fd63f21](https://github.com/ReyanshDixit/Vesqaryn/actions/runs/52606268386/job/162784671540) passed its contracts after the SQLite fix. Linux passed Chrome and Docker. The subsequent [Ollama startup probe](https://github.com/ReyanshDixit/Vesqaryn/actions/runs/52606268386/job/162784670936) hit a connection reset before inference. The workflow now uses bounded backoff for that read-only readiness probe and pins both container digests. No effectful action is retried.

On [14d4658](https://github.com/ReyanshDixit/Vesqaryn/actions/runs/52606640833/job/162785939604), the Qwen repeat reached inference but produced a step missing the exact required field set. Validation blocked execution. Default Ollama requests now constrain the JSON envelope and step fields at generation time, with temperature zero. The [provider tests](../tests/test_provider.py) check constraints and fallback configuration. Invalid plans still fail.
