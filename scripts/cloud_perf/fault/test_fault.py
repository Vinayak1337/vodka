"""Portable review of the opt-in diff at a pinned Git object, without changing it.
Usage: python3 -I -B test_fault.py --repo /path/to/vodka
"""
import argparse
import itertools
import os
from pathlib import Path
import random
import re
import struct
import subprocess
import sys
import tempfile
import unittest

PIN = "b41937665944205050d39aca516887a53b2796c9"
PATCH = Path(__file__).with_name("guard-fault-offset.patch")
NAME = "LARP_FAULT_OFFSET_GUARD"
SRC = "crates/larp-shader/src/"
LOWER = SRC + "emit/lower.rs"
LIB = SRC + "lib.rs"
IR = SRC + "emit/bitcode.rs"
FILES = (LOWER, LIB, IR, "crates/larp-gpu/src/shader_cache.rs",
         "crates/larp-gpu/src/pipeline/manifest.rs")


def blob(path):
    return subprocess.check_output([
        "git", "--no-replace-objects", "-C", str(REPO), "cat-file", "blob", PIN + ":" + path
    ])


def fragment(text, left, right):
    start = text.index(left)
    return text[start:text.index(right, start + len(left))]


def trial_key():
    # Serialize only the new switch's contribution, not the complete BLAKE3 key.
    value = os.environ.get(NAME)
    raw = (value or "").encode("ascii")
    name = NAME.encode("ascii")
    shader = name + b"=" + raw + b"\x00"
    warm = struct.pack("<Q", len(name)) + name
    warm += b"\x00" if value is None else b"\x01" + struct.pack("<Q", len(raw)) + raw
    print(int(value == "1"), shader.hex(), warm.hex())


class Fault(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = blob(LOWER).decode()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for path in FILES:
                f = base / path
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(blob(path))
            for reverse in (False, True):
                args = ["git", "apply", "--whitespace=error"]
                if reverse:
                    args.append("--reverse")
                subprocess.run(args + ["-"], cwd=tmp, input=PATCH.read_bytes(), check=True)
                if not reverse:
                    cls.patched = {path: (base / path).read_bytes() for path in FILES}
                    cls.new = (base / LOWER).read_text(encoding="utf-8")
                    cls.lib = (base / LIB).read_text(encoding="utf-8")
            for path in FILES:
                if (base / path).read_bytes() != blob(path):
                    raise ValueError("rollback differs: " + path)
        shader = blob(SRC + "emit/shader.rs").decode()
        if "pub const MEMORY_FAULTS: u32 = 4096;" not in shader:
            raise ValueError("unexpected fault table")
        cls.helper = fragment(cls.new, "fn fault_offset(", "\n}")
        cls.ops = re.findall(r"m\.bin\(block, Bin::(\w+), (\w+), (\w+)\)", cls.helper)
        cls.constants = {"places": 4095, "one": 1, "two": 2}

    def test_checkout_matches_experiment(self):
        for path in FILES:
            actual = (REPO / path).read_bytes().replace(b"\r\n", b"\n")
            self.assertEqual(actual, self.patched[path], f"candidate drift: {path}")

    def test_only_insertion_point_changes(self):
        gate = fragment(self.new, "fn memory(&mut self,", "\n    }")
        self.assertIn("self.memory_with_fault_mode(lo, hi, guard, guard_fault_offset())", gate)
        old, new = [fragment(s, "use super::shader::{MEMORY_", "\n    }")
                    for s in (self.old, self.new)]
        early = fragment(old, "        let places =", "        let faults =")
        pick = fragment(new, "        // Preserve instruction", "        let faults =")
        late = fragment(new, "        // Use the true successor", "        self.s.op(")
        self.assertIn("(!guarded_offset).then(|| fault_offset(&mut self.s.m, c, page))", pick)
        self.assertIn("place.unwrap_or_else(|| fault_offset(&mut self.s.m, self.cur, page))", late)
        self.assertIn("let at = self.begin_guarded(Some(missing));\n" + late, new)
        self.assertEqual(old.replace("MEMORY_FAULTS, ", "").replace(early, ""),
                         new.replace(pick, "").replace(late, ""))
        self.assertIn("let mut missing = self.s.m.cmp(c, pred::EQ, copy, zero);", new)
        self.assertIn("missing = self.s.m.bin(c, Bin::And, missing, g);", new)
        self.assertIn("&[faults, place, iu, page, iu, iu, iu, mask, align]", new)
        for fn in ["fn begin_guarded(", "fn end_guarded("]:
            self.assertEqual(*[fragment(s, fn, "\n    }") for s in (self.old, self.new)])
        self.assertIn("self.cur = then;", fragment(self.new, "fn begin_guarded(", "\n    }"))
        self.assertIn("self.cur = join;", fragment(self.new, "fn end_guarded(", "\n    }"))

    def test_ir_shape(self):
        self.assertEqual(self.ops, [("URem", "page", "places"), ("Add", "place", "one"),
                                    ("Shl", "place", "two")])
        for binding in ("places = m.i32(super::shader::MEMORY_FAULTS - 1)",
                        "one = m.i32(1)", "two = m.i32(2)"):
            self.assertIn(binding, self.helper)
        self.assertEqual(self.helper.count("m.bin("), 3)
        self.assertEqual(self.helper.count("let place = m.bin("), 2)

    def lane(self, page, copy, active, guarded):
        # Replay extracted operands in an abstract head → [then] → join CFG.
        # page is the already-clamped page. Extra u32 extremes stress modulo semantics.
        missing = copy == 0 and (active is None or active)
        executed = []
        state = {**self.constants, "page": page}
        for block in ("head", "then", "join"):
            if block == "then" and not missing:
                continue
            if block == ("then" if guarded else "head"):
                for op, a, b in self.ops:
                    x, y = state[a], state[b]
                    z = {"URem": int.__mod__, "Add": int.__add__, "Shl": int.__lshift__}[op](x, y)
                    state["place"] = z & 0xffffffff
                    executed.append(block)
            if block == "then":
                state["write"] = state["place"], state["page"]
        self.assertEqual(executed, ([] if guarded and not missing else
                                    ["then" if guarded else "head"] * 3))
        return state.get("write")

    def test_present_missing_disabled_and_unguarded(self):
        rng = random.Random(731)
        pages = [0, 1, 4094, 4095, 4096, (1 << 21) - 1, 0xffffffff]
        pages += [rng.randrange(1 << 21) for _ in range(1024)]
        for page, copy, active in itertools.product(pages, (0, 1, 0xffffffff), (False, True, None)):
            want = (4 * (1 + page % 4095), page) if copy == 0 and active is not False else None
            for guarded in (False, True):
                got = self.lane(page, copy, active, guarded)
                self.assertEqual(got, want)
                if got:
                    self.assertTrue(4 <= got[0] < 4 * 4096 and got[0] % 4 == 0)

    def test_mixed_waves_and_collisions(self):
        # Compare store requests, not the order or winning value of racing writes.
        for width in (32, 64):
            lanes = [(j * 4095 + 7, int(j % 3 == 0), j % 5 != 0) for j in range(width)]
            a, b = [[self.lane(*lane, mode) for lane in lanes] for mode in (False, True)]
            self.assertEqual(a, b)
            self.assertIn(None, a)
            self.assertEqual({x[0] for x in a if x}, {32})
            self.assertGreater(len({x[1] for x in a if x}), 1)

    def test_gate_and_cache_inputs(self):
        switches = fragment(self.lib, "pub const SWITCHES:", "];")
        self.assertEqual(switches.count('"' + NAME + '"'), 1)
        self.assertIn('std::env::var("' + NAME + '").as_deref() == Ok("1")', self.new)
        for src in ("lib.rs", "emit/lower.rs", "emit/bitcode.rs"):
            self.assertIn('include_str!("' + src + '")', self.lib)
        for path in ("shader_cache.rs", "pipeline/manifest.rs"):
            gpu = blob("crates/larp-gpu/src/" + path).decode()
            body = fragment(gpu, "for name in larp_shader::SWITCHES", "\n    }")
            for marker in ("name.as_bytes()", "std::env::var_os(name)", "as_encoded_bytes()"):
                self.assertIn(marker, body)
        runs = []
        for value in (None, "1", None, "0", "no", "1"):
            env = {k: v for k, v in os.environ.items() if k in ("SystemRoot", "WINDIR")}
            if value is not None:
                env[NAME] = value
            runs.append(subprocess.check_output([sys.executable, "-I", "-B", __file__, "--key"],
                                                env=env, text=True).split())
        self.assertEqual([r[0] for r in runs], list("010001"))
        self.assertEqual(runs[0], runs[2])
        self.assertEqual(runs[1], runs[5])
        for col in (1, 2):
            self.assertNotEqual(runs[0][col], runs[1][col])
            self.assertNotEqual(runs[3][col], runs[1][col])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--key", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    REPO = args.repo
    if args.key:
        trial_key()
    else:
        unittest.main(argv=[sys.argv[0]], verbosity=2)
