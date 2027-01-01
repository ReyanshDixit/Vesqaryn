# ADR 001 · Target controller qualification

Decision recorded 2026-12-30. Draft, production NO-GO. The [reference](../reference.md) is NOCA v0.0.2. [Prior acceptance matrix](../matrix.md) and [earlier hardware traces](../verification/README.md) remain historical evidence.

| Gap | Ownership | Check and boundary |
|---|---|---|
| A · Single command lifetime | terminal_session.py, tests/test_terminal_session.py | [Protocol](A.txt). One Docker init and shell per session, one command lock, no host fallback. |
| B · Coordinate-only input | accessibility.py, native/Desktop.swift, tests/test_accessibility.py | [Policy tests](B.txt). Single focused node, masked value, native Mac input gated by permissions. Linux AT-SPI and Windows UIA discovery are read-only. |
| C · Top-level DOM only | browser.mjs, tests/browser.test.mjs, tests/test_live_browser.py | [Local checks](C.txt). Same-origin frames and open shadow trees expose read-only regions. Selection uses the current observation. |
| D · Per-request target lifetime | service.py, tests/test_service.py | [Transport](D.txt), [independent replay](verifier.md). Service owns leases, intent and receipts. |
| E · Weak evidence links | agent_decode.py, planner.py, journal.py, orchestrator.py, assessment.py, pilot.py, live.py | [Evidence tests](E.txt). Exact action and config binding, typed postconditions, distinct operation citations. |
| F · Qualification | tests/test_campaign.py, tests/verify_*, check.sh | [Adversarial tests](F.txt). Hardware results under F/. |

## Authority and storage

The existing CLI and Live keep their local dispatch path. An explicit service process provides a separate controller API reusing Journal.exclusive, planner validation and the browser RPC. Use the same private VESQ_HOME across operators. A running service owns the dispatch lock for its lifetime. Stop it before using the CLI executor or Live. Never use different homes to control one desktop. This is a single-trusted-operator design, without multi-tenant authentication.

The planner's provider client stays in the operator. A child running isolated Python without site packages receives response bytes and a projection of policy over pipes. It has no provider environment, executes no model code, and returns data that the operator validates again. Process limits and timeouts are defense in depth. This is not an OS filesystem or network sandbox. Protect the checkout and OS account.

Service capabilities default to none. Merge the following into the private config only for an isolated test target. Configure a dedicated Chromium profile per [browser setup](../browser.md). Never attach to personal browser profiles.

```json
{
  "service_caps": ["browser", "desktop", "terminal"],
  "disposable_target": true,
  "lease_seconds": 120,
  "cdp": "http://127.0.0.1:9222",
  "live_apps": ["com.apple.TextEdit"],
  "terminal_env": ["LANG", "LC_ALL", "TZ", "TERM"],
  "image": "busybox@sha256:5b0da975d434fb4475a57a353c505122dffbe8b066b7414a3a4391e20bc41028"
}
```

Use only a trusted digest already present in Docker. The terminal uses a non-root disposable read-only container with private PID namespace, no network and bounded /work tmpfs. A command can still modify the entire session workspace. Shell built-in /bin/cd accepts paths under /work. Allowed environment exports persist. A nonzero exit is a finished command with success false. Inspect output and return_code. A completion marker is a framing aid, not proof against a hostile executable inside the same container. Never mount secrets or rely on it as a security boundary. Test interruption and inspect for orphan containers before reuse.

## Admission and protocol

Inject two different high-entropy ASCII secrets of 32–128 characters through the launcher's private environment, VESQ_TICKET and VESQ_OPERATOR. Never put them on argv, in config, or in source. Keep the operator secret away from agents. Never log request headers, payloads or results. Start python3 service.py with inherited stdin/stdout pipes. Write the ticket once as a line, then newline-delimited JSON with path, body and, only for an operator-approved second request, operator. Each reply has status and body. EOF closes the service. Use execute-async on the pipe for in-flight cancellation and heartbeat since a synchronous frame waits for its result.

Optional TLS requires an explicit loopback bind and a certificate whose SAN includes 127.0.0.1.

```sh
python3 service.py --bind 127.0.0.1 --port 9443 --cert server.pem --key server.key
```

A direct Python client can use standard HTTPS with the issuing CA. The example reads health only. Never disable certificate checks.

```python
import http.client, json, os, ssl
client = http.client.HTTPSConnection("127.0.0.1",9443,context=ssl.create_default_context(cafile="ca.pem"),timeout=8)
client.request("GET","/health",headers={"Authorization":"Bearer "+os.environ["VESQ_TICKET"]})
response = client.getresponse()
assert response.status == 200
print(json.load(response))
client.close()
```

All requests need bearer admission over HTTPS. Provide X-Operator only after separately reviewing the exact mutation. Body limit 262144 bytes. IDs are 32 lowercase hexadecimal characters generated independently using uuid.uuid4().hex.

1. POST /session/initiate with capabilities as a nonempty subset of the manifest. Store session_id and epoch. POST /session/heartbeat with session_id before expiry. One lease holder per requested resource. The lease does not freeze external applications.
2. Controller POST bodies contain session_id, epoch, operation_id, revision, step and args. The last three IDs bind an immutable intent. Supply args without op. Every dispatched operation advances epoch once. Use /session/heartbeat to read current epoch. A mutation first returns status approval and a nonce. Review all fields, then resubmit the identical body with nonce and separate operator authorization. Never auto-confirm a model proposal. Config changes invalidate pending approval. Restart to reload policy.
3. POST /command/execute or /command/execute-async with argv and optional env and timeout. Poll GET /operation/{operation_id}. POST /cancel with session_id and operation_id. Pending grants are revoked. Running effects may have crossed the dispatch boundary.
4. POST /browser/open with url. Use /browser/state with tab. For click, fill, select, navigate, scroll and close include tab and observation plus the action fields in planner.OPS. Close the owned tab explicitly before session cleanup. Expiry may leave a tab open. Nested frame and shadow actions are unsupported. CDP cannot guarantee detection of every native permission prompt or CAPTCHA. Use only disposable local fixtures.
5. POST /accessibility/preflight then /accessibility/snapshot with an optional allowed scope. GET /accessibility/roots and /accessibility/windows use X-Session, X-Epoch, X-Operation, X-Step and X-Revision. Only the focused root/window is exposed. For allowed actions include state_id and node_id. Text uses text, scroll uses dy of 1 or -1, key uses code 123–126 and modifiers drawn from shift and option. Secure or ambiguous controls fail closed. Arbitrary shortcuts, drag, retained image-coordinate binding and automatic screenshot fallback remain blocked. Scoped OCR is separate in Live. Re-observe after every mutation.
6. POST /session/cleanup with session_id. Intent is persisted before dispatch. The operations table stores only IDs, principal, status and digests. Only the latest same-epoch result is replayable in memory. A restart invalidates leases and converts running rows to uncertain. Inspect the effect externally. Only an operator may POST /reconcile with operation_id, inspected true and decision abandon. This never rolls back an effect. Clean up the old session before a fresh plan. Service completion means a controller returned a result. It cannot certify a user's goal.

## Replay

Run sh check.sh on each target. For live Chromium run VESQ_TEST_CDP with the disposable endpoint in the environment and node --test tests/browser.test.mjs. For Docker set VESQ_TEST_IMAGE to the locally pulled digest above and use python3 -m unittest discover -s tests -p test_terminal_session.py -v. The hosted Linux job pulls this digest automatically on GitHub-hosted runners for the named repository. The original regression's hardware gates remain explicit. Follow the [consent procedure](../verification/README.md) for each. Run them in disposable checkouts so historical evidence is preserved. Legacy task rows lacking citations must be reviewed before reuse.

## Execution record

[Hosted run 52767300932](https://github.com/ReyanshDixit/Vesqaryn/actions/runs/52767300932) tested 31544a9e97b641306c63d5ab830d7d2d053bbbb2. All three platform test jobs passed. The separate live-local workflow job was excluded by its existing branch condition. The [Linux excerpt](hosted.txt) preserves actual CDP traces and Docker cases. The [Intel regression](regression.txt) includes conditional skips. Never pool test counts across the two runs.

| Claim | Verdict | Evidence and scope |
|---|---|---|
| Docker session on Linux | live-verified | Job 163322841667 ran all six TerminalDocker cases. Agent death during dispatch was not tested. |
| Chromium controller on Ubuntu | live-verified | 0a4941bf190d4922943e4ef0fd9d8793 changed the fixture. 99b113be02704900968b4c6cd53fc481 rejected stale input. The dedicated Node run had six passes, zero skips, including the five nested Python cases. |
| Controller API and assessment | live-verified | Linux loopback TLS and real inherited pipe, journal, postcondition and stale approval tests. Crash recovery used a seeded running row. No process-kill recovery claim. |
| Desktop policy | mock-verified | [Mock trace](F/B/mock.json) with scripted approvals and a synthetic editor. |
| Intel desktop | blocked | [Health](F/B/health.json) and [preflight](F/preflight.json) show inactive_or_locked and no reported grants. [Synthetic Vision](F/B/vision.json) failed with OSStatus -6662. |
| Microphone and provider | blocked | [Mic](F/A/trace.json) has no physical input or draft. [NVIDIA](F/C/trace.json) shows Keychain unavailable and DNS failure before TLS. |
| Unlocked arm64, X11, Windows at 100% | blocked | Run 52767300932 exercised test runners only. No interactive target, desktop permission receipt, monitor geometry or input trace was available for these environments. |
| Local Chromium on Intel | blocked | [Launch](F/D-first.json) failed before CDP. |

The first Linux cleanup check failed to reap a detached child. Docker init required changing the PID guard and excluding both shell and init from child cleanup. An async test then found that the default 30-second timeout exceeded a 15-second session. The service now clamps the omitted timeout before validation. The provider helper's first build timed out and the next attempt reached DNS. No retries bypassed an approval. Independent review flagged pending cancellation, retention of stale responses and policy changes on disk. Regression coverage checks cancelled nonces and config invalidation. Only the current response is cached per session. Production release remains blocked.

[Supervised control, app identity, cancellation and effect checks](control.md)
