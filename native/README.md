# macOS desktop and speech

For the app, start with [Live setup and privacy](../docs/live.md). The raw helper below has broader capture options.

Build with sh native/build.sh then sh native/test.sh on a Mac with Swift 6.3.3 and matching SDK. Targets macOS 14+, defaults to the current process architecture (x86_64 or arm64). Rosetta shells can report x86_64. Cross-build from the repository root with a separate output directory.

```sh
out=$(mktemp -d)
VESQ_ARCH=arm64 VESQ_OUT="$out" sh native/build.sh
file "$out/desktop" "$out/Vesqaryn.app/Contents/MacOS/Voice"
```

Compilation does not verify behavior. Run the native tests and manual qualification on each actual machine. Keep the default app in place to find the operator. The speech bridge checks /usr/local/bin/python3 then /opt/homebrew/bin/python3. Check that path separately on Apple Silicon. Enable speech only when desired. No audio files are written. On-device speech depends on locale and device. Review every draft. Stop listening separately from stopping a task. Never put secrets in instructions or process arguments.

Use an unlocked disposable Aqua session. Grant Accessibility and Screen Recording only to the trusted executable or responsible launcher under Privacy & Security. Relaunch after permission changes. Capture returns sensitive PNGs. Coordinates use global display points.

The helper binds input to the current app, displays, pointer and available Accessibility focus metadata. It hashes window title, identifiers, geometry and control metadata without reading field contents. Missing focus, secure input mode or changed context blocks input. Pointer endpoints require an identifiable focused window. Keyboard input is limited to enabled text areas and search fields. Only arrows and short printable text are supported. Test with two windows, focus changes, a password prompt, locked session and revoked permissions before use.

Metadata can collide. Custom controls can misreport identity. Events can race manual input and lock transitions. No automatic takeover or semantic effect verification. No signed distribution. Avoid real accounts and consequential actions.
