# Selected-window observations

**Draft contract for the local candidate. The new CLI flags require the implementation patch. Do not run these examples against the baseline.**

Use a disposable unlocked macOS 14+ console and a blank TextEdit file. Close other documents. Review [baseline](baseline.md), [permission setup](../native/README.md) and [Live mode](../live.md) first. The preview requires Python 3.14, a Swift 6.3 toolchain with matching SDK and Node 24 for browser tests. No additional package is needed.

## Local text first

Build from the checkout and check the helper before starting. Leave the session alone if it reports blocked. Grant only the trusted launcher the required OS permissions. Recheck after changing permissions or rebuilding.

```sh
sh native/build.sh && sh native/test.sh
printf '%s\n' '{"op":"ax_preflight"}' | native/desktop
```

For a disposable CLI store, start with the instructions in [agent.md](../agent.md). Pick an OpenAI-compatible server you control. The following example uses a loopback endpoint. Set MODEL_ID to the exact served identifier. The model must already be installed and running. The example does not download weights or start a server.

```sh
export VESQ_HOME="$(mktemp -d)"
cp examples/disposable-mac.json "$VESQ_HOME/config.json"
export MODEL_ID='replace-with-served-id'
python3 - <<'PY'
import json, os
from v import HOME
from profiles import save
path = HOME / "config.json"
cfg = json.loads(path.read_text())
cfg.update(alias="private",live_apps=["com.apple.TextEdit"],
           models={"private":dict(base="http://127.0.0.1:8080/v1",
                                  model=os.environ["MODEL_ID"],vision=False)})
save(path,cfg)
PY
python3 v.py routes
python3 v.py agent --desktop --app com.apple.TextEdit 'Type Hello once'
```

For a configured NVIDIA text planner use the existing provider command and keep vision false. Never enter a credential as a command argument. The CLI uses the configured environment variable. Live has a separate Keychain path. Live uses the normal private store, independent of this temporary CLI store. Provider costs, retention, limits and model accuracy are outside Vesqaryn.

## Observation contract

The desktop service snapshot carries state_id and its observation_id alias, observed_at_ms, expires_in_ms, PID, app, window, focus fingerprint, root generation and a bounded AX tree. Treat every UI string as untrusted. Only the focused node is actionable. Use its element_id or the compatible focused alias with the current state_id. Other nodes provide context only. The grant expires within 30 seconds, is consumed once, and is invalidated by a new read, cancellation, changed policy, root, focused element or AX hash. Re-observe after every input and reconcile uncertain effects before doing anything else.

ScreenCaptureKit captures a single matched on-screen window without audio. Ambiguous windows, protected controls, inaccessible focus and trees exceeding 256 nodes stop the read. The coordinate mapping uses [pointPixelScale](https://developer.apple.com/documentation/screencapturekit/sccontentfilter/pointpixelscale), bounded to 2560 pixels on the longer edge. Use capture_geometry.pixels_per_point and logical_frame to translate window-local image pixels into global display points, including negative origins. [Vision observations](https://developer.apple.com/documentation/vision/vnrecognizedtextobservation) provide OCR boxes in both spaces. Local OCR is bounded to 64 lines and 4096 bytes. Missing actionable AX identity blocks capture even when OCR could read the pixels. An unlabeled safe focus can use OCR as fallback evidence. Redaction is heuristic. Do not target private documents or credentials.

## Sharing and migration

The CLI needs observe for local reads. The scoped text path offers focused semantics or up to 512 characters of filtered OCR. The authorized browser uses a separate DOM path, at most 24 visible controls and 512 characters. Each send requires review of the destination and proposed evidence. Provider requests also include model settings, task instructions and schema. Live never shares audio or pixels. With a genuine vision endpoint, set vision true on its profile, verify the vision route and add --screen to the command above. Only send-image releases the unredacted selected window PNG. There is no terminal image preview. A text-only model receives no pixels. A rejected proposal or expired observation requires fresh review. Scoped CLI input is restricted to short printable text and arrows.

Legacy full-display PNG requests now fail closed. Replace --desktop --screen with --desktop --app BUNDLE --screen on macOS. Linux and Windows lack an equivalent scoped PNG adapter. Mixed-scale physical monitors, live unlocked OCR, physical speech, credential-backed remote inference and user-owned sessions remain unverified. Capturing a changing desktop can race an event, and custom controls can misreport their state. The scoped CLI checks pixel hashes for vision approval. The lower-level pointer service relies on retained geometry and fresh AX evidence, which cannot detect all pixel-only changes.
