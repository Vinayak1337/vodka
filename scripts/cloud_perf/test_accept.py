"""Acceptance runner boundary tests; no Rust toolchain or game required."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).with_name("accept.py")
spec = importlib.util.spec_from_file_location("accept", SCRIPT)
accept = importlib.util.module_from_spec(spec)
spec.loader.exec_module(accept)


class Acceptance(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)

    def test_no_report_reuse_or_source_write(self):
        base = self.root / "base"
        base.mkdir()
        with self.assertRaises(ValueError):
            accept.new_output(base / "nested", [base])
        target = self.root / "out"
        accept.new_output(target, [base])
        with self.assertRaises(FileExistsError):
            accept.new_output(target, [base])

    def test_tamper_stops_before_kit_execution(self):
        kit = self.root / "kit"
        kit.mkdir()
        (kit / "cloud_checks.py").write_text("raise AssertionError('never execute')", encoding="utf-8")
        out = self.root / "out"
        command = [sys.executable, "-I", "-B", str(SCRIPT), "--baseline", str(self.root / "a"),
                   "--candidate", str(self.root / "b"), "--kit", str(kit), "--output", str(out)]
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        report = json.loads((out / "results.json").read_text(encoding="utf-8"))
        self.assertIn("wrong kit bytes", report["error"])
        self.assertEqual([x["step"] for x in report["commands"]], ["git-version"])
        self.assertEqual(report["native"]["DXC"], "not run")

    def test_pin_and_dirty_fail_separately(self):
        run = accept.Run(self.root)
        with patch.object(run, "step", return_value="0" * 40):
            with self.assertRaisesRegex(ValueError, "pin mismatch"):
                run.checkout("baseline", self.root)
        with patch.object(run, "step", side_effect=[accept.PIN, "?? untracked"]):
            with self.assertRaisesRegex(ValueError, "not clean"):
                run.checkout("baseline", self.root)

    def test_linux_refuses_native(self):
        run = accept.Run(self.root)
        with patch.object(accept.platform, "system", return_value="Linux"):
            with self.assertRaisesRegex(ValueError, "Windows"):
                run.native(self.root, self.root, self.root)
        self.assertFalse(run.report["commands"])

    def test_offline_env_and_switch_reset(self):
        with patch.dict(os.environ, {"GIT_DIR": "bad", accept.SWITCH: "1", "CARGO_NET_OFFLINE": "false"}):
            run = accept.Run(self.root)
        self.assertNotIn(accept.SWITCH, run.env)
        self.assertNotIn("GIT_DIR", run.env)
        self.assertEqual(run.env["CARGO_NET_OFFLINE"], "true")
        self.assertEqual(run.env["GIT_ALLOW_PROTOCOL"], "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
