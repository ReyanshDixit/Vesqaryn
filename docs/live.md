# Vesqaryn Live on Intel macOS

Engineering preview for disposable targets. Keep the app in the trusted checkout. It runs Python and a native helper from that location. Review changes before rebuilding. There is no signed installer or sandbox boundary.

## Setup

Use an unlocked macOS 14+ console, Swift 6.3 with a matching SDK and Python 3.14 at /usr/local/bin/python3 or /opt/homebrew/bin/python3. Browser mode also needs Node 24. Build from the repository root.

```sh
sh native/build.sh && sh native/test.sh
python3 v.py routes
```

Live uses ~/.vesqaryn/config.json, reads it at launch and ignores shell overrides. Quit before editing. To explicitly allow changes on a disposable target, run this once. This also enables the shared CLI mutation policy. Change True to False to revoke it and restart the app. Keep other config intact.

```sh
python3 - <<'PY'
from v import HOME
from journal import private_home
from profiles import save
import json
if not private_home(HOME):
    raise SystemExit("Check private home permissions")
p = HOME / "config.json"
if p.is_symlink():
    raise SystemExit("Refusing symlink")
data = json.loads(p.read_text()) if p.exists() else {}
data["disposable_target"] = True
save(p, data)
PY
open native/Vesqaryn.app
```

In Window OCR mode use Request Screen Recording and Request Accessibility. Review the responsible app/helper in System Settings → Privacy & Security, then quit and reopen. The helper checks access separately. Denial, lock, secure input, ambiguous windows and missing focus must halt. Never grant access to an unknown executable. Rebuilds may require fresh permissions. Only TextEdit is allowed by default. The optional live_apps array replaces the bundle allowlist. Only add trusted editors with disposable documents. Never allow shells, consoles or password managers.

## Try a local task

1. Open a new empty TextEdit document. Put the caret in it. Keep a single document visible and no sensitive content in the window.
2. In Live keep Window OCR, com.apple.TextEdit and Literal offline selected. Enter **Type Hello**. Alternatively choose Listen locally and say **Hey Pilot type Hello**. Verify the draft first.
3. Choose Observe target, switch to TextEdit within four seconds, then return to Live after the menu bar says act. Inspect the proposed text, context and OCR. Try Pause here first. The proposal must disappear and nothing should be typed.
4. Observe again. Approve the exact action, return to the same document within four seconds and release modifiers. Wait for verify. Compare the before and after text with the actual document. Confirm only if Hello appeared exactly once. A changed hash alone proves no semantic result.
5. Repeat on a fresh document. During the countdown say **Hey Pilot correct type World**. Review the replacement draft and observe again. Stop + mute or **Hey Pilot stop** ends listening and invalidates pending work. Pause leaves listening enabled. Corrections replace the goal and require a new observation. They cannot reverse an already posted event.

The mic starts off. Allow Microphone and Speech Recognition only when prompted. English (US) on-device recognition must be available. Otherwise use the keyboard. While enabled, nearby sound enters the local recognizer, including bystanders. Use a quiet private room. A wake phrase filters transcripts after recognition and cannot authenticate a speaker. Unprefixed speech is discarded. Commands require quiet gaps. Recognition can miss interruptions, especially while finalizing, in system dialogs or at the five-minute cutoff. Use the buttons for reliable control. Mute alone keeps the task active. Close the window to stop both.

## NVIDIA or another planner

Keep your configured text-only NVIDIA Ultra profile. If needed select it before opening Live.

```sh
python3 v.py provider nvidia nvidia/nemotron-3-ultra-550b-a55b
python3 v.py routes
```

Turn off Literal offline and inspect the planner address. Enter a fresh API key only in the secure field and choose Save key. Delete or rotate it in Keychain Access under dev.vesqaryn.live.planner. The app uses a non-synchronizing Keychain item per base URL and key name. It passes the key through a private pipe for the approved request, then sends an HTTPS Authorization header. The CLI still uses its own environment. Do not enter secrets in goals, URLs, documents or model names. A compromised account, checkout or provider can expose data.

For another OpenAI-compatible chat completions service merge these fields with your existing private configuration, replacing example values. Restart Live. Credentials require a pinned HTTPS base. A keyless loopback server may omit key_env and the pin. Live excludes the default Ollama route and port 11434. No model server is required for literal actions.

```json
{
  "routes": {"planner": "mine"},
  "models": {"mine": {"base": "https://example.org/v1", "model": "YOUR_MODEL", "allow_remote": true, "key_env": "MY_MODEL_KEY"}},
  "credential_endpoints": {"MY_MODEL_KEY": "https://example.org/v1"}
}
```

Try “Type Hello into this empty document using one desktop text action.” Live captures one frontmost scoped window via ScreenCaptureKit and extracts up to 4096 bytes of text locally with Vision. No image or audio goes to the model. Each Send once releases the displayed goal, filtered OCR or tab data, context identifiers, recent verified actions, system instructions, tool schema and model settings to the selected endpoint. Check every preview. Redaction is heuristic. Providers may retain requests, bill or throttle. Invalid proposals halt. Only short printable text and arrow keys in eligible fields are allowed on desktop. No pointer actions or app launches in Live. The existing CLI has separate broader capabilities.

## Browser and recovery

Use a [dedicated disposable Chromium profile](browser.md). Set cdp in the private config to http://127.0.0.1:9222 and restart. Select CDP tab and paste the exact tab ID from the tab listing. Keep that tab active. Try **Click #go** on a trusted local fixture in literal mode. The planner may propose visible click, fill or scroll only. The adapter checks freshness again. A page can still cause consequential network effects on click or input. Never attach a personal profile.

The private SQLite journal contains approved action arguments including typed text and selectors, task IDs, event metadata, hashes and result flags. Raw OCR, audio, images, page contents and the complete goal are excluded from Live evidence. Screen previews remain visible in the app. An in-flight provider request can finish after interruption, delaying restart until timeout. No automatic retry. For uncertain or interrupted effects inspect the target manually, then use the task ID displayed by Live. After a crash run recover with no worker running. Abandon records a failed task and never undoes input.

```sh
python3 v.py recover
python3 v.py list
python3 v.py inspect TASK_ID
python3 v.py resolve TASK_ID abandon
```

## Verification

```sh
python3 -m unittest discover -s tests -v
sh native/build.sh && sh native/test.sh
sh tests/run_live_browser.sh "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
```

[Linux Chrome integration evidence](https://github.com/ReyanshDixit/Vesqaryn/actions/runs/52714419865/job/163144338738) covers four real browser cases with scripted approvals on a disposable page. Observe → click → recheck verified Count 1. Cancellation, changed page and interrupted review passed. [Policy tests](../tests/test_live.py) exercise denied permissions, stale consent, redaction and recovery. [Speech tests](../native/speech_test.swift) exercise command parsing and permission combinations.

Intel macOS compiled both binaries and refused the locked session. Local headless Chromium and Brave failed before CDP startup. The interactive TextEdit procedure, TCC prompts, actual microphone and recognition, Keychain round trip, remote AI planning from Live, multi-display behavior and other editors remain unverified. The reported NVIDIA CLI probe and system-info task cover only the CLI. Production release remains blocked.
