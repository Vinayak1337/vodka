"""CLI-level regression suite, isolated from any runner checkout."""
import json
from pathlib import Path
from subprocess import run
import sys
import unittest

HERE = Path(__file__).resolve().parent
TOOL = HERE / "eligibility.py"
EXAMPLE = HERE / "eligibility.example.json"


def cli(args, data=None, want=0):
    p = run([sys.executable, "-I", "-B", str(TOOL), *args],
            input=data, text=True, capture_output=True, check=False)
    if p.returncode != want:
        raise AssertionError((p.returncode, p.stdout, p.stderr))
    if want:
        assert not p.stdout
        return p.stderr
    return json.loads(p.stdout)


class Screening(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(EXAMPLE.read_text(encoding="utf-8"))

    def report(self):
        return cli(["-"], json.dumps(self.doc))

    def test_example_and_collective_budget(self):
        r = cli([str(EXAMPLE)])
        self.assertEqual(r, self.report())
        self.assertEqual(r["totals"], {"bindings": 5, "half_sites": 3, "review_only": 3})
        fit, over = r["signatures"]
        self.assertEqual((fit["current_dwords"], fit["proposed_dwords"]), (60, 64))
        self.assertEqual(over["proposed_dwords"], 65)
        self.assertEqual([x["blockers"] for x in over["candidates"]], [["signature_budget"]]*2)
        self.assertEqual([x["decision"] for x in r["half_sites"]], ["review_only", "keep_f32", "keep_f32"])

    def test_missing_and_non_boolean_facts(self):
        s = self.doc["signatures"][0]
        del s["tables"]
        self.assertTrue(all("signature_budget" in i["blockers"] for i in self.report()["signatures"][0]["candidates"]))
        s["tables"] = 4
        s["candidates"][0]["static_index"] = 1
        s["candidates"][1]["gpu_written"] = 0
        self.doc["half_sites"][0]["signed_zero_exact"] = None
        self.assertEqual(self.report()["totals"]["review_only"], 0)

    def test_range_and_alignment(self):
        a, b, c = self.doc["signatures"][0]["candidates"]
        a["host_va"] = 2**64-16
        b["host_va"] += 16
        c["last_byte_exclusive"] = 1025
        r = self.report()["signatures"][0]["candidates"]
        self.assertEqual([s["blockers"] for s in r], [["range"], ["host_alignment"], ["immutable","range"]])

    def test_reject_ambiguous_inputs(self):
        for raw in ('{"schema":"x","schema":"y"}', '{"schema":NaN}', '[]', '{}',
                    '{"schema":"vodka.eligibility.v1","half_sites":[{"id":"x"},{"id":"x"}]}',
                    '{"schema":"vodka.eligibility.v1","half_sites":[{"id":"x","half_inptus":true}]}'):
            self.assertIn("error:", cli(["-"], raw, 2))

    def test_only_allow_listed_half_ops(self):
        for site in self.doc["half_sites"]:
            site["operation"] = "v_fma_f16"
        for site in self.report()["half_sites"]:
            self.assertIn("operation", site["blockers"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
