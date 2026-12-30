# Intel Mac qualification · speech and desktop

These two explicit checks run from the checkout. Use an isolated unlocked Aqua console with a trusted local account. Close unrelated documents and other agents. The executable responsible for a TCC request can differ between Terminal, the compiled helper and the app. Review only the intended signing identity under System Settings → Privacy & Security. Rebuilds may require fresh consent. The tests never unlock the desktop, grant permissions or reset TCC.

## A · physical input

Run `VESQ_PHYSICAL_MIC=isolated VESQ_VERIFY=A sh check.sh` only with consent in a quiet private room, with the built-in mic selected as default, audible speakers, Samantha and on-device English (US) recognition available. Allow Microphone and Speech Recognition when prompted. The first authorization can outlast the test deadline. Recheck permissions before repeating. Without explicit isolation the command enumerates devices and stops before listening.

The test uses the production Listener and Session command handler. A local spoken stimulus must arrive through the selected physical device and produce exactly one matching draft. No saved recording, synthetic transcript or manual draft can qualify. The listener requires a stable nonempty stream, positive finite RMS, matching device, local recognition and a final result for an instruction. Stopping removes the tap and cancels recognition. Release evidence checks engine and tap accounting in this process, not the state of other microphone clients. Only the expected command remainder may appear in evidence.

[A.json](A.json) is blocked. A zero reading with zero frames is not a measurement of room silence. The PCM unit test exercises level math only. Synthetic PCM never enters the recognition acceptance path.

## B · approved editor exercise

1. Build with `sh native/build.sh`. Run `printf '%s\n' '{"op":"ax_preflight"}' | native/desktop`. The helper requires a logged-in, unlocked console, Accessibility, Screen Recording, Input Monitoring and permission to post events. The post-event preflight is separate from the Accessibility check. A false result reports availability for the testing process only.
2. Use a disposable target already enabled in the private configuration. Require disposable_target true, desktop in service_caps, com.apple.TextEdit in live_apps and no desktop denial. Do not weaken a policy to force a pass. Quit the service before testing so the real store lock is available.
3. Open one unsaved plain text TextEdit document. Use 32 lines of exactly **Hello World** joined by LF, no final LF, with the insertion point at the end. Make fewer than 20 lines visible. Generate the fixture with `python3 -c 'print("\n".join(["Hello World"]*32),end="")'`. Do not include personal data.
4. Run `VESQ_EDITOR=isolated VESQ_VERIFY=B sh check.sh` in an interactive terminal. Grant local observation only when ready. Switch to TextEdit during each countdown. After the observation return to Terminal with Command-Tab. Enter only global display points inside the editor. Read each exact request and enter the displayed nonce only for the action you authorize. Release modifiers before dispatch. Verify each observed effect manually. Rejection consumes the pending approval. Never retry an uncertain effect before inspecting it and reconciling its journal entry.
5. Check the first text insertion of ** Café**, Shift–Left selection, pointer move, caret click, drag selection and scroll. The second read uses SCStream. Other reads use SCScreenshotManager. Both request only the selected window without audio, with accurate Apple Vision OCR. A matching visible fixture line must have edit distance zero. The value hash includes the whole AX editor value, and the evidence keeps only recognized fixture lines. The trace contains digests and coordinates, no raw pixels, nonces, full window text or API credentials. Discard the test document without saving.

[B.json](B.json) is the real test. [vision.json](vision.json) is a separate synthetic-image Vision diagnostic. [mock.json](mock.json) uses the historical bitmap simulator in an isolated test directory. Its pass cannot satisfy the editor gate. The two native capture methods, actual key and pointer effects, AXPress, focus, select and set_value still require live evidence. The TextEdit scenario does not exercise every semantic control.

## Boundaries

The service exposes the focused AX node and an ordered tree digest of the focused window, bounded to 256 nodes. It fails closed on unsupported, sensitive or oversized targets. Plaintext AX values are excluded from snapshots. Pointer actions require retained capture metadata and geometry, a matching focus and tree, and a hit on the focused text area. The system can change between the last check and event delivery. No automatic replay is permitted. Arrow combinations are restricted to Shift and Option. Printable Unicode uses bounded UTF-16 chunks. Existing Live voice controls still require manual review. The broader actions are on the desktop service path.

[Regression and lint log](checks.txt). Hardware probes overwrite the corresponding evidence files on rerun. Preserve a clean checkout for comparison. Release remains blocked.
