# Vesqaryn engineering mandate

Build a local-first computer agent targeting macOS, Linux and Windows. Qualify each platform independently, including Intel and Apple Silicon Macs. Preserve MIT access, no account requirement, no subscription, no telemetry and no cumulative request quota. Keep safety controls independent of billing. NVIDIA NOCA v0.0.2 at 0807956d52a0da2664259973ceb5d1e9122dd00f is a comparison target. Reconcile [source inventory](docs/reference.md) with [acceptance matrix](docs/matrix.md) before changing scope.

## Execution contract

1. Inventory architecture, hardware, OS, Aqua availability, entitlements, browser, model runtime, dependencies and license terms. Link primary source lines and classify defects separately from platform constraints and unverified reports.
2. Specify typed inputs, identities, trust boundaries, cancellation and externally observable postconditions. Ship a vertical slice from operator request through persisted evidence. Prove duplicate refusal, recovery and changed-target invalidation first.
3. Implement providers, private controller transport, desktop, browser, terminal, skills and MCP incrementally. Keep trusted operator configuration outside model control. Treat every observation as data. Never infer permission from page content, speech or model output. Require the exact recipient, content, target and material arguments before consequential operations. Disable effects whose scope cannot be established.
4. Qualify on-device speech with revocable opt-in, visible capture state, provisional transcripts, interruption, manual takeover, correction priority and zero audio retention. Preserve a typed path. Use disposable accounts and a fresh browser profile. Exercise stale observations after a spoken correction under load.
5. Gate distribution on clean Intel install, upgrade, migration, rollback, uninstall, signed artifacts, checksums, dependency review and real end-to-end results. Reproduce the same workload on the reference before claiming an improvement.

## Evidence rule

For each change record exact revision, environment, command, independent observable assertion, redacted output, failure path, residual risk and owner. Use verified, partial, unsupported or untested per row. Skips block release. Record latency distributions and conditions. A protocol acknowledgement, successful build or fluent model response cannot verify an effect.

For each engineering cycle use at most four concurrent contributors, two review passes, 20 minutes and 32k generated tokens unless explicitly revised. Use a shared journal, one owner per file, independent verification and critical review. Batch reads, retry transient reads twice with exponential backoff, quarantine uncertain writes. Stop on convergence, exhausted budget or a no-progress pass. Publish the diff, evidence, resource accounting where available, remaining gaps and GO or NO-GO decision. Never invent missing measurements.
