import tempfile
import threading
import unittest
from pathlib import Path
from platforms import desktop, executable, launch, validate_input, fingerprint


class PlatformChecks(unittest.TestCase):
    def test_scoped_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            app = root/"Example.app"
            app.mkdir()
            link = root/"Alias.app"
            link.symlink_to(app)
            cfg = dict(disposable_target=True, apps=dict(real=str(app), alias=str(link)))
            self.assertEqual(executable("real", cfg, "Darwin"), app)
            for name in ("alias","unknown","../real"):
                with self.assertRaises(PermissionError):
                    executable(name,cfg,"Darwin")

    def test_cancelled(self):
        event = threading.Event()
        event.set()
        for fn, arg in ((launch,"editor"),(desktop,{"op":"observe"})):
            with self.assertRaises(PermissionError):
                fn(arg,{},event)

    def test_stale(self):
        current = dict(x=10,y=5,width=80,height=25,window=1)
        a = dict(op="click",x=10,y=5,context=fingerprint(current))
        validate_input(a,current)
        for change in (dict(window=2), dict(x=12),dict(height=5)):
            with self.assertRaises(PermissionError):
                validate_input(a,current | change)

    def test_pinned_bundle_mismatch_before_dispatch(self):
        import plistlib
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp).resolve()/"Example.app"
            (app/"Contents").mkdir(parents=True)
            (app/"Contents"/"Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier":"org.example.other"}))
            cfg = dict(disposable_target=True, apps=dict(editor=dict(path=str(app),bundle_id="org.example.editor")))
            self.assertEqual(executable("editor",cfg,"Darwin"),app,"Canonical pinned path must resolve")
            with patch("platforms.platform.system",return_value="Darwin"), patch("platforms.subprocess.Popen") as start:
                with self.assertRaises(PermissionError,msg="Replaced bundle identity must reject launch"):
                    launch("editor",cfg,threading.Event())
                self.assertFalse(start.called,"Bundle mismatch reached native activation")
