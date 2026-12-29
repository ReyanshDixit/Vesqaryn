"""Experimental local adapters. The operator owns the alias map and executable paths."""
import base64
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import time
import uuid


def check(value):
    if not value:
        raise PermissionError("target unavailable or observation stale")


def run(*cmd, data=b""):
    return subprocess.run(cmd, input=data, capture_output=True, check=True, timeout=5).stdout


def executable(name, cfg, system):
    check(cfg.get("disposable_target") is True and isinstance(name, str))
    raw = cfg.get("apps", {}).get(name)
    check(isinstance(raw, str) and raw and raw.isprintable())
    path = Path(raw)
    check(path.is_absolute() and str(path.resolve(strict=True)) == raw)
    if system == "Darwin":
        check(path.suffix == ".app" and path.is_dir())
    else:
        check(path.is_file() and os.access(path, os.X_OK))
        if system == "Windows":
            check(re.match(r"^[A-Za-z]:\\", raw) and path.suffix.lower() == ".exe")
        else:
            check(system == "Linux")
    return path


def launch(name, cfg, cancel):
    system = platform.system()
    check(not cancel.is_set())
    path = executable(name, cfg, system)

    def front():
        if system == "Darwin":
            health = run(Path(__file__).parent/"native"/"desktop", data=b'{"op":"health"}')
            check(json.loads(health).get("ok"))
            script = "ObjC.import('AppKit'); $.NSWorkspace.sharedWorkspace.frontmostApplication.bundleURL.path.js"
            return Path(run("/usr/bin/osascript", "-l", "JavaScript", "-e", script).decode().strip())
        return Path(state()["app"])

    if front() != path:
        check(not cancel.is_set())
        if system == "Darwin":
            run("/usr/bin/open", "-a", str(path))
        else:
            keep = ("PATH", "HOME", "SystemRoot", "USERPROFILE", "TEMP", "XDG_SESSION_TYPE",
                    "DISPLAY", "XDG_SESSION_ID", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "XAUTHORITY")
            subprocess.Popen([str(path)], cwd=path.parent, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             env={k: os.environ[k] for k in keep if k in os.environ})
        for _ in range(15):
            check(not cancel.wait(.2))
            if front() == path:
                break
        else:
            return {"ok": False, "error": "foreground_unconfirmed"}
    return {"ok": True, "foreground": name, "observation": uuid.uuid4().hex}


def linux_state():
    env = os.environ
    sid = env.get("XDG_SESSION_ID", "")
    display = env.get("DISPLAY", "")
    check(env.get("XDG_SESSION_TYPE") == "x11" and re.fullmatch(r":\d+", display)
          and re.fullmatch(r"[a-zA-Z0-9]+", sid) and os.geteuid() != 0)
    session = run("/usr/bin/loginctl", "show-session", sid).decode().splitlines()
    check({"Active=yes", "Remote=no", "LockedHint=no", "Type=x11", "Display="+display,
           "User="+str(os.geteuid())} <= set(session))
    check(run("/usr/bin/xrandr", "--listactivemonitors").splitlines()[0] == b"Monitors: 1")
    window = int(xdo("getactivewindow"))
    pid = int(xdo("getwindowpid", str(window)))
    w, h = map(int, xdo("getdisplaygeometry").split())
    pointer = dict(line.split("=") for line in xdo("getmouselocation", "--shell").decode().splitlines())
    return dict(window=window, pid=pid, app=os.readlink(f"/proc/{pid}/exe"),
                width=w, height=h, x=int(pointer["X"]), y=int(pointer["Y"]))


def xdo(*parts, data=b""):
    return run("/usr/bin/xdotool", *parts, data=data)


# Only this fixed program reaches PowerShell. Requests arrive as JSON on stdin.
WINDOWS = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$a=[Console]::In.ReadToEnd() | ConvertFrom-Json
Add-Type -AssemblyName System.Windows.Forms,System.Drawing
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class UI {
 [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
 [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p);
 [DllImport("user32.dll")] public static extern IntPtr OpenInputDesktop(uint f,bool i,uint a);
 [DllImport("user32.dll")] public static extern bool CloseDesktop(IntPtr d);
 [DllImport("user32.dll",CharSet=CharSet.Unicode,ExactSpelling=true)] public static extern bool GetUserObjectInformationW(IntPtr d,int n,System.Text.StringBuilder s,int l,out int size);
 [DllImport("user32.dll")] public static extern bool SetCursorPos(int x,int y);
 [DllImport("user32.dll")] public static extern void mouse_event(uint f,uint x,uint y,uint d,UIntPtr e);
}
'@
$d=[UI]::OpenInputDesktop(0,$false,1)
if ($d -eq [IntPtr]::Zero) {throw 'locked'}
try {
 $b=New-Object Text.StringBuilder 128
 $size=0
 if (![UI]::GetUserObjectInformationW($d,2,$b,256,[ref]$size) -or $b.ToString() -ne 'Default') {throw 'desktop'}
} finally {[void][UI]::CloseDesktop($d)}
if ([Windows.Forms.Screen]::AllScreens.Count -ne 1 -or [Windows.Forms.SystemInformation]::TerminalServerSession) {throw 'session'}
$r=[Windows.Forms.Screen]::PrimaryScreen.Bounds
$p=[Windows.Forms.Cursor]::Position
$h=[UI]::GetForegroundWindow()
[uint32]$proc=0
if (![UI]::GetWindowThreadProcessId($h,[ref]$proc)) {throw 'focus'}
$app=(Get-Process -Id $proc).Path
if (!$app) {throw 'inaccessible'}
$s=@{app=$app;window=$h.ToInt64();pid=$proc;x=$p.X;y=$p.Y;width=$r.Width;height=$r.Height}
if ($a.expected) {
 foreach ($k in $s.Keys) {if ($s[$k] -ne $a.expected.$k) {throw 'stale'}}
}
switch ($a.op) {
 'capture' {
  $im=New-Object Drawing.Bitmap $r.Width,$r.Height
  $g=[Drawing.Graphics]::FromImage($im)
  $g.CopyFromScreen(0,0,0,0,$r.Size)
  $m=New-Object IO.MemoryStream
  $im.Save($m,[Drawing.Imaging.ImageFormat]::Png)
  [Convert]::ToBase64String($m.ToArray())
 }
 'move' {if (![UI]::SetCursorPos($a.x,$a.y)) {throw 'move'}}
 'click' {
  if ($a.x -ne $p.X -or $a.y -ne $p.Y) {throw 'move first'}
  [UI]::mouse_event(6,0,0,0,[UIntPtr]::Zero)
 }
 'state' {$s | ConvertTo-Json -Compress}
 default {throw 'unsupported'}
}
"""


def windows(op, **kwargs):
    exe = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    return run(exe, "-NonInteractive", "-NoProfile", "-Command", WINDOWS,
               data=json.dumps(dict(op=op, **kwargs)).encode()).strip()


def state():
    if platform.system() == "Linux":
        return linux_state()
    check(platform.system() == "Windows")
    return json.loads(windows("state").decode("utf-8-sig"))


def fingerprint(s):
    return hashlib.sha256(json.dumps(s, sort_keys=True).encode()).hexdigest()


def validate_input(args, current):
    check(args["context"] == fingerprint(current))
    if args["op"] in ("move", "click"):
        for k, extent in (("x", "width"), ("y", "height")):
            check(type(args[k]) is int and 0 <= args[k] < current[extent])
            check(args["op"] != "click" or current[k] == args[k])
    else:
        check(args["op"] == "text" and args["text"].isascii() and args["text"].isprintable()
              and 0 < len(args["text"]) <= 256)


def desktop(args, cfg, cancel):
    check(not cancel.is_set())
    op = args["op"]
    linux = platform.system() == "Linux"
    ops = ["health", "observe", "move", "click"] + (["text"] if linux else [])
    check(op in ops)
    current = state()
    extra = {}
    if op == "observe" and args.get("capture") is True:
        check(not cancel.is_set())
        if linux:
            png = run("/usr/bin/import", "-window", "root", "png:-")
        else:
            png = base64.b64decode(windows("capture", expected=current).decode("utf-8-sig"), validate=True)
        check(png.startswith(b"\x89PNG\r\n\x1a\n") and len(png) <= 3000000 and current == state())
        extra["screens"] = [base64.b64encode(png).decode()]
    elif op not in ("observe", "health"):
        check(cfg.get("disposable_target") is True)
        validate_input(args, current)
        check(not cancel.is_set())
        if not linux:
            windows(op, x=args["x"], y=args["y"], expected=current)
        elif op == "text":
            xdo("type", "--file", "-", data=args["text"].encode())
        elif op == "move":
            xdo("mousemove", str(args["x"]), str(args["y"]))
        else:
            xdo("click", "1")
        current = state()
        if op == "move":
            check(all(current[k] == args[k] for k in ("x", "y")))
    return dict(ok=True, context=fingerprint(current), observation=uuid.uuid4().hex,
                displays=[dict(x=0,y=0,width=current["width"],height=current["height"])],
                operations=ops, **current, **extra)
