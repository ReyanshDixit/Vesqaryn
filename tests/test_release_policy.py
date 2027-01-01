import ast
import hashlib
from pathlib import Path
import re
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ReleasePolicy(unittest.TestCase):
    def test_runtime_dependencies(self):
        files = list(ROOT.glob("*.py"))
        self.assertTrue(files,"no Python runtime found")
        allowed = sys.stdlib_module_names | {f.stem for f in files}
        for path in files:
            approved = allowed | ({"pyatspi"} if path.name=="accessibility.py" else set())
            tree = ast.parse(path.read_bytes())
            for node in ast.walk(tree):
                if isinstance(node,ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node,ast.ImportFrom):
                    names = [node.module or ""]
                else:
                    continue
                self.assertFalse([n for n in names if n.split(".")[0] not in approved],
                                 "review new runtime dependency in "+path.name)

    def test_manifest_integrity(self):
        seen = set()
        for line in (ROOT/"SHA256SUMS").read_text().splitlines():
            digest,name = line.split("  ",1)
            self.assertRegex(digest,r"^[0-9a-f]{64}$")
            relative = Path(name)
            self.assertFalse(relative.is_absolute() or ".." in relative.parts or name in seen)
            seen.add(name)
            path = ROOT/relative
            self.assertTrue(path.is_file() and not path.is_symlink())
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),digest,name)
        self.assertTrue({"v.py","native/test.sh","mcp_transport.py","runtime_limits.py"} <= seen)

    def test_credential_patterns(self):
        pattern = re.compile(rb"(?:nvapi-|github_pat_|gh[pousr]_|sk-)[A-Za-z0-9_-]{24,}|-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----")
        self.assertTrue(pattern.search(b"ghp_"+b"a"*32),"scanner lost its positive control")
        manifest = (ROOT/"SHA256SUMS").read_text().splitlines()
        for line in manifest:
            path = ROOT/line.split("  ",1)[1]
            self.assertFalse(pattern.search(path.read_bytes()),"possible secret in "+path.name)
