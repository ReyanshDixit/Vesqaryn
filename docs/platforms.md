# Desktop target requirements

An approved launch resolves an alias in operator configuration. Example for macOS with a trusted disposable session only.

```json
{"disposable_target":true,"apps":{"editor":"/System/Applications/TextEdit.app"}}
```

Use python3 v.py lite launch '{"op":"open","name":"editor"}'. Inspect the resolved path before approving. Require a canonical absolute path to a trusted GUI app. Exclude interpreters, launchers, links and user-writable locations. Verify foreground independently. Mac requires the built desktop helper and JXA AppKit access.

Linux requires a local unlocked single-monitor X11 session, matching logind display, xrandr, xdotool and ImageMagick import in /usr/bin. Supports health, observe, optional PNG capture, move, click and short printable ASCII text. Wayland is unsupported. Windows requires local single-monitor default desktop, Windows PowerShell with Add-Type and Forms. Supports health, observe, capture, move and click. Use 100% scaling. Windows uses inherited anonymous pipes. Windows ACL, cancellation and screen operation need live testing.

Move before clicking and use the new context. Only disposable test pages and synthetic input are appropriate. Session indicators are best effort. Focus races, app replacement, modifiers, secure fields and pointer takeover are unresolved. Images over 3 MB are rejected. No Linux or Windows live qualification. Policy tests cover paths, cancellation and stale input only.

On Windows use a new dedicated store, for example a missing folder under your user profile. The operator creates a protected directory for the current user, administrators and SYSTEM. Existing broad ACLs are rejected and never rewritten. A shared temporary directory is unsuitable as the store itself.
