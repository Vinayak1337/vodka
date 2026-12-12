"""Deterministic offline tests, including the parser and CLI contract."""
import hashlib
import importlib.util
import io
import itertools
import json
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
CLI = HERE / "shader_decisions.py"
FIXTURE = HERE / "synthetic-evidence.json"


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


policy = load(CLI)


def run(*args, data=b""):
    return subprocess.run([sys.executable, "-I", "-B", str(CLI), *map(str, args)],
                          input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=10, check=False)


class DecisionTests(unittest.TestCase):
    def test_reference_agreement(self):
        # The previous pinned audit is optional when shipping just this CLI.
        ref = HERE / "check_shader_contracts.py"
        if not ref.exists():
            ref = HERE.parent / "contracts-output" / "check_shader_contracts.py"
        if not ref.exists():
            self.skipTest("reference audit not bundled")
        baseline = load(ref)
        self.assertEqual(policy.RULES, baseline.RULES)
        for family, (required, blockers) in baseline.RULES.items():
            self.assertEqual(len(set(required + blockers)), len(required + blockers))
            facts = policy.expected(family)
            for key in facts:
                for value in (True, False, 1, 0, None, "?", [], {}):
                    current = {**facts, key: value}
                    reported = "original" if policy.explain(family, current) else "review"
                    self.assertEqual(reported, baseline.classify(family, current))

    def test_complete_required_and_blocker_boolean_subspaces(self):
        # Exhaustive over each group with the other fixed at its sole safe state.
        for family, groups in policy.RULES.items():
            goal = policy.expected(family)
            for group in groups:
                for vals in itertools.product((True, False), repeat=len(group)):
                    current = {**goal, **dict(zip(group, vals))}
                    bad = {k for k in current if current[k] != goal[k]}
                    reasons = policy.explain(family, current)
                    self.assertEqual({r["field"] for r in reasons}, bad)
                    self.assertEqual(len(reasons), len(bad))

    def test_tri_state_policy_projections(self):
        # Full 3^6 and 3^8 spaces of the original kit; added gates held safe.
        for family, fields in (
            ("sun", "far stable raster_valid static moving disocclusion"),
            ("ssr", "opaque rough hit stable same_surface glass edge camera_cut"),
            ("local", "static hit_valid coverage ordering_ok off_screen headlight moving_caster"),
        ):
            goal = policy.expected(family)
            for vals in itertools.product((False, True, None), repeat=len(fields.split())):
                current = {**goal, **dict(zip(fields.split(), vals))}
                self.assertEqual(not policy.explain(family, current), current == goal)

    def test_field_diagnostics(self):
        for family in policy.RULES:
            goal = policy.expected(family)
            for k, value in goal.items():
                partial = goal.copy()
                del partial[k]
                self.assertEqual(policy.explain(family, partial),
                                 [{"field": k, "reason": "missing"}])
                unsafe = "required_false" if value else "blocker_present"
                for v, code in [(not value, unsafe), (None, "unknown")] + [
                    (val, "not_boolean") for val in (0, 1, 1.0, {}, [], "", "true")]:
                    self.assertEqual(policy.explain(family, {**goal, k: v}),
                                     [{"field": k, "reason": code}])
            self.assertEqual(policy.explain(family, {**goal, "typo": True}),
                             [{"field": "typo", "reason": "unrecognized_fact"}])

    def test_every_cross_group_unsafe_or_unknown_pair(self):
        for family, (required, blockers) in policy.RULES.items():
            goal = policy.expected(family)
            for a, b, x, y in itertools.product(required, blockers, (False, None), (True, None)):
                reasons = policy.explain(family, {**goal, a: x, b: y})
                self.assertEqual([r["field"] for r in reasons], [a, b])

    def test_bad_or_unrecognized_family_and_facts(self):
        for family in ("other", 1, None, [], {}):
            self.assertEqual(policy.explain(family, {}), [{"field": "family",
                                                          "reason": "unknown_family"}])
        for facts in (False, 0, 1, [], None, "false"):
            self.assertEqual(policy.explain("sun", facts),
                             [{"field": "facts", "reason": "missing_or_not_object"}])

    def test_batch_and_entry_limits(self):
        for batch in (None, {}, [], {"version": True, "cases": [{"id": "a"}]},
                      {"version": 1, "cases": []}, {"version": 1, "cases": [None]},
                      {"version": 1, "cases": [{"id": "a"}, {"id": "a"}]},
                      {"version": 1, "cases": [{"id": "a", "meta": 3}]},
                      {"version": 1, "cases": [{"id": "a"}], "typo": "x"},
                      {"version": 1, "cases": [{"id": "../a"}]},
                      {"version": 1, "cases": [{"id": "a", "family": "sun",
                                               "facts": {"bad key": 1}}]}):
            with self.assertRaises(policy.InvalidEvidence):
                policy.evaluate(batch)
        limited = [{"id": str(i)} for i in range(policy.MAX_CASES)]
        response = policy.evaluate({"version": 1, "cases": limited})
        self.assertEqual(len(response["results"]), len(limited))
        self.assertTrue(all(r["label"] == "original" for r in response["results"]))
        with self.assertRaises(policy.InvalidEvidence):
            policy.evaluate({"version": 1, "cases": limited + [{"id": "extra"}]})
        with self.assertRaises(policy.InvalidEvidence):
            policy.explain("sun", {str(i): False for i in range(policy.MAX_FIELDS + 1)})

    def test_json_boundary(self):
        quoted = {"text": 'quoted "[' * 100 + "}"}
        self.assertEqual(policy.read_batch(io.BytesIO(json.dumps(quoted).encode())), quoted)
        for bad in (b'{"family":"sun","family":"ssr"}', b'{"facts":{"a":1,"a":2}}',
                    b'{"facts":NaN}', b'Infinity', b'-Infinity', b'\xff', b'{',
                    b'[' * 5000 + b']' * 5000, b' ' * (policy.MAX_BYTES + 1)):
            with self.assertRaises(policy.InvalidEvidence):
                policy.read_batch(io.BytesIO(bad))


class CommandLine(unittest.TestCase):
    def test_fixture_and_stdin_identical_read_only(self):
        data = FIXTURE.read_bytes()
        a = run(FIXTURE)
        b = run("-", data=data)
        self.assertEqual((a.returncode, b.returncode), (0, 0), (a.stderr, b.stderr))
        self.assertEqual(a.stdout, b.stdout)
        self.assertEqual(hashlib.sha256(FIXTURE.read_bytes()).digest(), hashlib.sha256(data).digest())
        result = json.loads(a.stdout)
        self.assertIs(result["dry_run"], True)
        cases = result["results"]
        self.assertEqual([c["label"] for c in cases], ["review", "original"] * 3)
        self.assertEqual([len(c["reasons"]) for c in cases], [0, 4, 0, 3, 0, 4])
        self.assertEqual([r["field"] for r in cases[-1]["reasons"]],
                         ["color", "confidence", "available_before_decision", "wet_road"])

    def test_no_partial_classifications(self):
        mixed = json.loads(FIXTURE.read_bytes())
        mixed["cases"].append({"id": "bad name"})
        for args, data in [(("-",), json.dumps(mixed).encode()), (("-",), b"null"),
                           (("-",), b'{"version":1,"version":1,"cases":[{"id":"a"}]}'),
                           ((HERE,), b""), ((HERE / "absent.json",), b"")]:
            proc = run(*args, data=data)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stdout, b"")
            self.assertTrue(proc.stderr)
            self.assertNotIn(b"Traceback", proc.stderr)

    def test_rules(self):
        proc = run("--rules")
        self.assertEqual(proc.returncode, 0)
        data = json.loads(proc.stdout)["families"]
        self.assertEqual(set(data), {"sun", "local", "ssr"})
        for family, (req, neg) in policy.RULES.items():
            self.assertEqual(data[family], {"must_be_true": req, "must_be_false": neg})


if __name__ == "__main__":
    unittest.main(verbosity=2)
