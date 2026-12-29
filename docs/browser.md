# Operator CDP adapter

Use Node 24 and a trusted, dedicated Chromium instance only. Start with a disposable profile. CDP grants control of **all tabs** in that instance to local clients. Never expose this port or attach to personal profiles. Keep downloads disabled in your test environment. Close Chrome and discard the dedicated profile when done.

```sh
profile=$(mktemp -d)
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --user-data-dir="$profile" --remote-debugging-address=127.0.0.1 --remote-debugging-port=9222 --no-first-run &
export VESQ_CDP=http://127.0.0.1:9222
echo '{"op":"tabs"}' | node browser.mjs
VESQ_TEST_CDP=$VESQ_CDP node --test tests/browser.test.mjs
```

Operator stdin accepts tabs, open (url), observe (tab). Every other request requires tab and observation from a fresh foreground observation. Supported actions include navigate (url), click (selector), fill (selector and text), scroll (dy), close. Use the selector returned by controls, including the observation suffix for anonymous elements. Refocus manually. On timeout, inspect the target before deciding whether to retry.

Only use the helper directly for reviewed actions on trusted test pages. It has no approval UI or network isolation. Text and titles can contain private information and hostile instructions. Full markup passes through local process memory for hashing. Query strings and fragments are omitted from returned URLs. Password inputs and common sensitive field names are rejected, but mislabelled fields, page scripts and private page content remain risks. Never enter secrets. No Safari, upload/download management, frames, permission dialogs, CAPTCHA, or credential handling.

The digest covers document loader, markup, interactive geometry and focus and non-sensitive input values. It misses sensitive input values, canvas and script state. Navigation and close have a race after checking. Synthetic clicks may be ignored. Two stable reads after an action cannot establish business success. Check independent postconditions and resolve uncertainty manually.

## Semantic targeting

The adapter discovers labels from ARIA names, associated labels, placeholders and visible button text. Inspect controls for a unique visible enabled candidate matching the requested role and label. If several match, ask the operator to clarify. A control with a unique safe ID retains its #id selector. Other references have the form @7:0123456789abcdef. Pass the returned selector verbatim together with the full observation and tab. Never reuse a reference across observations. Empty labels, form-associated actions, obvious consequential labels, cross-origin link clicks and download links require manual handling. This filter cannot establish the intent of arbitrary scripts or non-English labels.

Inspiration from Skyvern's [redaction and element mapping](https://github.com/skyvern-ai/skyvern/blob/cdb4a94ee28999e55d56d738fcd091d8359b9969/skyvern/webeye/scraper/scraper.py#L372-L457) and [action resolution](https://github.com/skyvern-ai/skyvern/blob/cdb4a94ee28999e55d56d738fcd091d8359b9969/skyvern/webeye/actions/handler.py#L887-L980). The implementation here uses isolated-world DOM snapshots without adding attributes. This is a limited heuristic tree. No full accessibility tree, image matching, frame or shadow DOM support. Hashing can expose low-entropy data through guessing. Restrict to disposable test content.
