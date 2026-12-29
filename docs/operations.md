# Operator runbook

## Reproduce

Tested source environment was a six-core 2.6 GHz Intel Core i7 with 16 GB RAM, macOS 26.7.3 build 25G416. Python 3.14.7, Node 24.21.0, Swift 6.3.3. Deployment target macOS 14 is a compile setting. Earlier systems and Apple Silicon have no qualification. The code uses standard libraries, macOS frameworks and optional operator-installed services. No vendored models. Review each model, container, browser and provider license separately.

From the checkout run the following with optional live-test environment variables unset for the offline baseline.

```sh
sh check.sh
shasum -a 256 -c SHA256SUMS
```

The [current record](platform-checks.txt) has 32 Python passes, 3 skips, 2 Node passes and 1 skip. The [earlier baseline](checks.txt) is retained separately. Native compilation and negative checks run separately. The benchmark uses nearest-rank p50 and p95 across 25 new interpreter launches and 25 warm journal tasks. Parent CPU time excludes child CPU. Parent maximum RSS is in bytes on Darwin and cumulative. Cold means a new process with potentially warm filesystem caches. These are development measurements, not service objectives or model latency.

## Blockers and diagnosis

- The execution environment denied loopback binding with EPERM. The original local model planning command returned PermissionError on the Mac. See the [hosted pass](matrix.md#hosted-evidence-after-the-local-run) for the separate Linux test. The current CLI reports provider unavailable. Installed Ollama model manifests alone establish no inference result. Start the selected service in a normal operator session, verify the configured name and base, then run VESQ_TEST_MODEL=1 python3 -m unittest discover -s tests -p test_channel.py -v. Repeat with a second compatible provider only after explicit cost and privacy review.
- Docker socket access was denied. Use [the Docker and MCP tests](extensions.md) with disposable resources. Never grant broad socket access to resolve a denial. Require verified network isolation, container removal after cancellation, absence of surviving processes, traversal rejection and atomic side-effect reconciliation before enabling real work. A forced termination can still strand a container.
- Chromium headless shell launch with a fresh profile failed with SIGTRAP in this environment. No personal browser was attached to the agent. Use [the dedicated browser protocol](browser.md). A stale page requires a new observation and a new approval. Never bypass CAPTCHA, permission prompts or login. No protected fields or consequential clicks.
- Desktop health returned inactive_or_locked in the execution context. This does not establish the physical lock state. In a logged-in unlocked Aqua session run sh native/build.sh and sh native/test.sh. Review the actual executable in System Settings → Privacy & Security → Screen & System Audio Recording and Accessibility. Grant only after reviewing the source. Relaunch after permission changes. Never inherit another app's permissions intentionally. Repeat after locking, revocation, monitor changes and foreground app restart. Require refusal before input.
- Open native/Vesqaryn.app in place for the optional speech draft UI. It checks /opt/homebrew/bin/python3 and /usr/local/bin/python3. Finder may not inherit shell settings. Confirm that the CLI and UI use the same home and provider. Keep the microphone off until explicit consent. The app requests microphone and speech permissions on enable, requires on-device support and has no audio file writer. Confirmed text can be sent to the configured provider. Text appears in process arguments and private storage. Use Stop listening to close capture. Task stop is separate. Revoke access in Privacy & Security. Provider retention is governed by the provider.
- For integrated qualification, use local test content with two different destinations. While a proposed action is pending, confirm a spoken correction on the same task. Check the old digest is refused, the original destination receives zero requests and the new destination receives exactly one after fresh approval. Repeat during dispatch, disconnection, manual takeover, simultaneous speech and noise. Record first interim, final and action timestamps for at least 30 trials per condition and report p50/p95. No such measurements exist yet.

## Update, rollback and incident handling

Stop listening, exit the UI, stop active tasks and inspect outstanding effects. Shut down all writers. Copy the entire private home into protected storage offline before updating. Record git rev-parse HEAD and the schema version. Use a new checkout, run checks with a fresh home, then test against a copy of the old store. Schema v1 initializes transactionally and rejects newer databases. No cross-version migration has been qualified. Roll back using the prior checkout and matched backup only after reconciling external effects. Never replay work from a stale backup.

For uninstall, quit helpers, close the disposable browser, verify no vesq- containers remain and revoke grants. Remove the checkout and only the dedicated home after retaining needed evidence. Delete private backup copies separately according to policy. Do not remove shared services or models. Changing or deleting the database does not undo external actions.

The repository owner is the proposed incident and security update contact. Disable affected adapters, revoke compromised credentials at their issuer, preserve redacted operation IDs and report privately to the maintainer. Never post raw journals in issues. Before any release, review dependency and CI action revisions, pin CI actions by verified commit, qualify migration and clean uninstall, sign and notarize, publish independent build checksums and re-run all matrix rows on a clean machine. The checked-in manifest covers source and test inputs only. No signed distribution or byte-reproducible binary claim.
