# Independent replay · 2026-12-30 14:09 UTC

Darwin x86_64 working tree at f2291027cf630b4b5dd9142a0153f24e88a1ea19 with test_campaign.py SHA-256 a3553669e83abc28737f79da20f8d91403796ea097bc9e8c5f29b19f4e1fd156. Python 22 passed and five skipped. Node three passed and three skipped. No failures in this subset.

| Suite | Passed | Boundary |
|---|---:|---|
| service | 6 | Inherited pipe, stale approval after pending cancellation and config edit, lease and operation replay, seeded interrupted intent. TCP bind denied. TLS and trust rejection exercised over socket pair. |
| assurance | 4 | Evidence citations, revisions, profile and postcondition checks |
| terminal_session | 4 | Protocol, argument limits, waiting cancellation and refusal without Docker. Five Docker cases skipped. |
| accessibility | 3 | Mock focus and semantic policy only |
| campaign | 4 | Bad frames and dispatch, untrusted instructions, stale target, write boundaries |
| agent_decode | 1 | Isolated plan policy |
| browser.test.mjs | 3 | Selector and schema validation. Three real CDP cases skipped locally. |

Source inspection confirmed the Docker init parent guard, cleanup exclusions for PID 1 and the current shell, browser read-only nested regions, and observation/focus checks. Live process reaping, browser effects, unlocked desktop input and network listener behavior require separate evidence. No release promotion from this subset.

```sh
for suite in service assurance terminal_session accessibility campaign agent_decode; do
  env -u NVIDIA_API_KEY -u VESQ_TEST_IMAGE python3 -m unittest discover -s tests -p "test_${suite}.py" -v || exit 1
done
env -u VESQ_TEST_CDP node --test tests/browser.test.mjs
```
