"""Test command wiring with a fake compiler; no real DXC or game is required."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("audit_dxc", Path(__file__).with_name("audit_dxc.py"))
dxc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dxc)


class AuditTests(unittest.TestCase):
    def test_pinned_and_release_flags(self):
        self.assertEqual(12, len(set(dxc.SHADERS)))
        with patch.object(dxc, "run", return_value=subprocess.CompletedProcess([], 0, b"hlsl", b"")) as run:
            self.assertEqual(b"hlsl", dxc.read_blob(Path("repo"), "shader.hlsl"))
            self.assertIn(dxc.PIN + ":shaders/replace/shader.hlsl", run.call_args.args[0])

    def test_compile_and_reflect(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "abcd.compute.hlsl").write_text("fixture", encoding="utf-8")
            def compiler(args, cwd):
                self.assertEqual(tuple(args[1:1 + len(dxc.FLAGS)]), dxc.FLAGS)
                self.assertEqual(cwd, directory)
                self.assertIn("abcd.compute.hlsl", args)
                (cwd / args[args.index("-Fo") + 1]).write_bytes(b"DXBC" + bytes(30))
                if "-Fc" in args:
                    self.assertNotIn("-Qstrip_reflect", args)
                    (cwd / args[args.index("-Fc") + 1]).write_text("resource table", encoding="utf-8")
                else:
                    self.assertIn("-Qstrip_reflect", args)
                return subprocess.CompletedProcess(args, 0, b"", b"")
            with patch.object(dxc, "run", side_effect=compiler):
                variants = dxc.compile_one(Path("dxc"), directory, "abcd")["variants"]
            self.assertEqual(variants["release"]["status"], "compiled")
            self.assertEqual(variants["reflection"]["assembly_listing"], "resource table")

    def test_failure_not_masked(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "abcd.compute.hlsl").write_text("fixture", encoding="utf-8")
            failed = subprocess.CompletedProcess([], 31, b"", str(directory).encode())
            with patch.object(dxc, "run", return_value=failed):
                variants = dxc.compile_one(Path("dxc"), directory, "abcd")["variants"]
            self.assertTrue(all(v == {"status": "failed", "exit": 31, "error": "<scratch>"}
                                for v in variants.values()))


if __name__ == "__main__":
    unittest.main()
