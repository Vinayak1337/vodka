"""Synthetic DXC-style fixtures only. No compiler, game or GPU is used."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("compare_dxc.py")
spec = importlib.util.spec_from_file_location("compare_dxc", SCRIPT)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


def fixture():
    report = dict(baseline_commit=c.PIN, common_flags=c.FLAGS, release_extra_flags=["-Qstrip_reflect"],
                  reflection_extra_flags=["-Fc", "<listing>"], dxc_version="synthetic", results=[])
    for h, (sha, group, registers) in c.EXPECTED.items():
        lines = ["; Pipeline Runtime Information:", f"; NumThreads=({group[0]},1,1)",
                 "; Resource Bindings:", ";", "; Name Type Format Dim ID HLSL Bind Count",
                 "; ---- ---- ------ --- -- --------- -----"]
        for i, register in enumerate(registers.split()):
            name = register.replace(",space0", "").replace("b0", "cb0")
            lines.append(f"; r{i} texture f32 2d T{i} {name} 1")
        lines.extend([";", "target triple = ..."])
        release = dict(status="compiled", exit=0)
        report["results"].append(dict(shader=h, source_sha256=sha, variants=dict(
            release=release, reflection=dict(release, assembly_listing="\r\n".join(lines)))))
    return report


class TestComparison(unittest.TestCase):
    def setUp(self):
        self.report = fixture()
        self.row = self.report["results"][0]
        self.ref = self.row["variants"]["reflection"]

    def first(self):
        return c.compare(self.report)["results"][0]

    def test_all_twelve_including_shared_header(self):
        self.assertEqual(c.compare(self.report)["counts"]["match"], 12)
        self.assertIn("t253,space1", c.EXPECTED["96ccb14ef981fd85"][2].split())
        self.assertIn("b0,space0", self.first()["reflected_registers"])

    def test_register_and_space_drift(self):
        self.ref["assembly_listing"] = self.ref["assembly_listing"].replace(
            "t248,space1", "t248, space2").replace("s1 1", "s7 1")
        self.assertEqual(self.first()["status"], "drift")
        self.assertEqual(self.first()["unexpected"], ["s7,space0", "t248,space2"])

    def test_group_mismatch(self):
        self.ref["assembly_listing"] = self.ref["assembly_listing"].replace("32,1,1", "64, 1, 1")
        self.assertTrue(self.first()["group_mismatch"])
        self.assertEqual(self.first()["status"], "drift")

    def test_missing_register_only_not_proven_elision(self):
        self.ref["assembly_listing"] = "\n".join(
            line for line in self.ref["assembly_listing"].splitlines() if "t249,space1" not in line)
        self.assertEqual(self.first()["status"], "possible_elision")
        self.assertEqual(self.first()["declared_not_seen"], ["t249,space1"])

    def test_unparsed_not_a_match(self):
        original = self.ref["assembly_listing"]
        for bad in ("", original.replace("s1 1", "s1 5"), original.replace("s1 1", "s2 1"),
                    original.replace("s1 1", "bogus"), original.replace("NumThreads", "Threads"),
                    original.split("\r\n;\r\ntarget")[0]):
            self.ref["assembly_listing"] = bad
            self.assertEqual(self.first()["status"], "unknown")

    def test_missing_coverage_and_failed_compiler(self):
        self.row["variants"]["release"]["exit"] = 2
        self.assertEqual(self.first()["status"], "unknown")
        self.report["results"].pop(0)
        self.assertEqual(self.first()["status"], "unknown")

    def test_mislabeled_source_or_baseline(self):
        self.row["source_sha256"] = "f"*64
        self.assertEqual(self.first()["status"], "unknown")
        self.report["baseline_commit"] = "f"*40
        with self.assertRaises(ValueError):
            c.compare(self.report)

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "audit.json"
            for expected in (0, 1, 2):
                path.write_text(json.dumps(self.report), encoding="utf-8")
                p = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), str(path)],
                                   capture_output=True, text=True)
                self.assertEqual(p.returncode, expected, p.stderr)
                if expected != 2:
                    self.assertEqual(len(json.loads(p.stdout)["results"]), 12)
                self.ref["status"] = "failed"
                if expected == 1:
                    self.report["results"].append(self.row)


if __name__ == "__main__":
    unittest.main()
