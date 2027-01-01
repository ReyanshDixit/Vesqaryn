# Supervised desktop and browser control

Build with `sh native/build.sh && sh native/test.sh`. Use the [permission and fixture setup](../native/README.md) on a disposable, unlocked macOS 14+ account. No new external dependencies. Use a trusted checkout and trusted installed applications. Run `python3 v.py lite launch '{"op":"open","name":"editor"}'` with this entry in the private apps map and disposable_target explicitly enabled.

```json
{"editor":{"path":"/System/Applications/TextEdit.app","bundle_id":"com.apple.TextEdit"}}
```

Review the exact plan and approve through the existing operator. NSWorkspace activates the unique running instance or opens the registered application and checks its foreground PID, path and bundle. Legacy paths derive the identifier from Info.plist. Pin the identifier explicitly. This does not attest the code signature or guarantee a new document.

## Controller sequence

Keep the authenticated envelope, lease, revision, operation ID, epoch and operator nonce described in [the controller guide](README.md). POST /accessibility/find takes snapshot arguments plus an exact query such as `{"scope":"com.apple.TextEdit","query":{"role":"AXTextArea"}}`. It returns matching IDs and a fresh snapshot. Only the focused element may act. Refocus manually and observe again for other matches. No fuzzy or hidden-control selection.

For one approved mutation pass state_id and node_id, with text for type_text or set_value. Prefer writable AX selected text. Otherwise post bounded Unicode pairs to the selected PID. Shortcuts are arrows 123–126 with optional shift or option. Click, move, drag and scroll require retained capture geometry for pointer coordinates. Use global logical points inside the focused editor. Unscoped legacy Mac mutations are refused. Use the [scoped CLI](../perception/README.md) for short text and arrows or the service for pointer control.

The helper re-reads the window and checks value hashes, selection, cursor or visible range as applicable. Selection movement alone cannot prove a particular semantic outcome. Generic AXPress remains uncertain without an independently known effect. Inspect the target before reconciliation. Never repeat an ambiguous mutation. Physical takeover or expiry can interrupt work. Send /session/stop with session_id to invalidate pending grants and signal running operations, or /cancel with the operation ID. Use concurrent authenticated TLS for in-flight cancellation. The synchronous pipe accepts the next request after a synchronous operation returns. Stop cannot undo delivered events. Normal termination allows paired events to finish. Process crashes and forced termination can still interrupt input.

## Browser

Use only [a fresh dedicated Chromium profile](../browser.md). The configured loopback CDP address is operator-supplied and cannot prove profile provenance. No profile import. Navigate within one origin. A different scheme, host or port requires a new approved open. Review the exact tab and observation. The service expires browser mutation authority after 30 seconds. Re-observe before retrying a read. Stable post-action observations check fill/select value, scroll direction, navigation URL or a changed page after a click. A changed page cannot prove an external transaction.

## Qualification

Run `sh check.sh` and the isolated Chromium test in the browser guide. Run `VESQ_EDITOR=isolated VESQ_VERIFY=B sh check.sh` only after setting up the disposable document and permissions. Test app activation separately. Intel and Apple Silicon use the same source with native builds. Neither platform has live input qualification here. Linux AT-SPI and Windows UIA discovery remain read-only. Existing launch and limited input adapters on those systems need separate qualification. The browser tests do not verify OS input. Release remains NO-GO.
