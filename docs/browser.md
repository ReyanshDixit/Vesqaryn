# Operator CDP adapter

Use Node 24 and a trusted, dedicated Chromium instance only. Start with a disposable profile. CDP grants control of **all tabs** in that instance to local clients. Never expose this port or attach to personal profiles. Keep downloads disabled in your test environment. Close Chrome and discard the dedicated profile when done.

```sh
profile=$(mktemp -d)
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --user-data-dir="$profile" --remote-debugging-address=127.0.0.1 --remote-debugging-port=9222 --no-first-run &
export VESQ_CDP=http://127.0.0.1:9222
echo '{"op":"tabs"}' | node browser.mjs
VESQ_TEST_CDP=$VESQ_CDP node --test tests/browser.test.mjs
```

Operator stdin accepts tabs, open (url), observe (tab). Every other request requires tab and observation from a fresh foreground observation. Supported actions include navigate (url), click (selector), fill (selector and text), scroll (dy), close. Use simple ID selectors from controls. Refocus manually. On timeout, inspect the target before deciding whether to retry.

Only use the helper directly for reviewed actions on trusted test pages. It has no approval UI or network isolation. Text and titles can contain private information and hostile instructions. Full markup passes through local process memory for hashing. Query strings and fragments are omitted from returned URLs. Password inputs and common sensitive field names are rejected, but mislabelled fields, page scripts and private page content remain risks. Never enter secrets. No Safari, upload/download management, frames, permission dialogs, CAPTCHA, or credential handling.

The digest covers document loader, markup, interactive geometry and focus but misses some live values, canvas and script state. Navigation and close have a race after checking. Synthetic clicks may be ignored. The fresh sample after 300 ms cannot establish business success. Check independent postconditions and resolve uncertainty manually.
