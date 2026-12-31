# Running a supervised computer task

Use a disposable, unlocked desktop with no accounts, credentials or private content. An approved click can run arbitrary page JavaScript. Close unrelated apps. Do not use this preview for purchases, submissions, messages, permission changes or authentication. Model quality affects every proposed action.

## macOS example

Use Python 3.14 with Command Line Tools and a trusted OpenAI-compatible endpoint. Run from the checkout in one terminal. This uses a fresh private store and does not edit existing profiles. Inspect [the sample](../examples/disposable-mac.json) before opting in. It enables mutations and authorizes one app alias. The actual launch still requires approval.

```sh
sh native/build.sh
export VESQ_HOME="$(mktemp -d)"
cp examples/disposable-mac.json "$VESQ_HOME/config.json"
python3 v.py lite desktop '{"op":"health"}'
```

Stop if the result reports inactive_or_locked, a permission error or an untrusted foreground session. See [native setup](../native/README.md). Use a trusted installation only. The operator never grants OS permissions. Use this command to test launch without model inference.

```sh
python3 v.py lite launch '{"op":"open","name":"editor"}'
```

Check the exact resolved app path. Use the returned ID and challenge with approve and run as shown in the [quick start](../README.md). Inspect the foreground app independently before resolving. Native launch cannot guarantee a new blank document.

Configure the [selected window profile](perception/README.md) and prepare a blank TextEdit document.

```sh
python3 v.py agent --desktop --app com.apple.TextEdit 'Type Hello once'
```

1. Review the endpoint and type **observe** to permit local AX and OCR reads. Switch to the intended window during the delay.
2. Review each text request before typing **send**. Optional **--screen** requires a vision route. **send-image** releases the unredacted selected window PNG. No full-display fallback is available.
3. The provider proposes one step. The operator rejects mismatched context, unsupported actions and unrelated browser targets. A question collects a clarification for the next turn. Inspect proposed arguments. Type **act** to authorize one action, then restore the target focus before the countdown ends.
4. The controller checks state again. After the action it takes a fresh observation. Inspect the physical result. Type **next** only for a verified intermediate outcome, **done** for a verified final result. Press Enter to withhold confirmation. The model cannot mark the task complete. Input and observation failures can leave work in review or uncertain.
5. Use stop TASK from another terminal sharing the same VESQ_HOME to interrupt. Blocking prompts may need Enter to exit. An existing model request or already dispatched action might finish. A paused interactive session cannot resume from stale observations. Stop it, inspect the effect and start a fresh session for remaining work. Use resolve TASK abandon to retire a review after independent inspection. Never repeat an uncertain action automatically.

## Browser example

Follow [CDP setup](browser.md) for a dedicated Chromium profile and a trusted test page. Use a disposable store with disposable_target enabled. Inspect tabs locally to identify your test tab. Do not send unrelated tabs to a model.

```sh
echo '{"op":"tabs"}' | node browser.mjs
python3 v.py agent --tab "$TAB_ID" --until-text 'Moved' 'Click the visible button labelled Next record once.'
```

Replace TAB_ID with the selected target ID via a shell variable. This example assumes a page with that button and postcondition. The observation contains visible text, labels and synthetic references, not an image. An exact text match is a page assertion only. It cannot prove an external transaction. A match already present can finish without a click.

## Boundaries

One step per model call and one reviewed effect per iteration. The loop uses configured step and time budgets. A socket timeout applies per I/O, so slow external services can overrun the session deadline. Default local storage is plaintext, including goals, arguments and browser results. Event logs retain IDs and digests. Screenshot bytes are discarded before journal persistence. OS buffers, screenshots taken by other apps, provider retention and chat histories are outside this guarantee. Voice creates reviewed CLI tasks separately. It does not control the interactive loop or stream audio into it.
