"""Bit-level guard differential. Not a substitute for Rust, DXIL or GPU tests."""
from itertools import product
from pathlib import Path
import unittest


def zero_compare(w, flush):
    return (w & 0x7fffffff) < (0x800000 if flush else 1)


def normal(w):
    return 0 < ((w >> 23) & 255) < 255


def guards(a, b, flush):
    return zero_compare(a, flush) or zero_compare(b, flush), zero_compare(b, flush)


def boundary_words():
    for sign, exponent, mantissa in product((0, 1), range(256), (0, 1, 0x400000, 0x7fffff)):
        yield (sign << 31) | (exponent << 23) | mantissa


class StrictSelect(unittest.TestCase):
    def test_every_normal_exponent_excludes_zero(self):
        for a in boundary_words():
            if normal(a):
                self.assertFalse(zero_compare(a, True))
                self.assertFalse(zero_compare(a, False))

    def test_other_operand_retains_bit_result(self):
        # The exact same product SSA node is used, so even its quiet/signalling
        # NaN payload or a mode-specific subnormal need not be predicted.
        scales = (0x00800000, 0xff7fffff, 0xc0000000, 0x3f800000)
        sentinels = (0x00000000, 0x80000000, 0x7fc00001, 0xff800000, 0x00000001)
        for a, b, flush in product(scales, boundary_words(), (False, True)):
            old, new = guards(a, b, flush)
            self.assertEqual(old, new)
            for result in sentinels:
                self.assertEqual(0 if old else result, 0 if new else result)

    def test_unsafe_arms_blocked(self):
        for a in (0, 0x80000000, 1, 0x807fffff, 0x7f800000, 0xff800000, 0x7fc00001, 0x7f800001):
            self.assertFalse(normal(a))
        for a in (0, 0x80000000, 1, 0x807fffff):
            self.assertEqual(guards(a, 0xc0000000, True), (True, False))

    def test_draft_keeps_proof_boundaries(self):
        # Static guardrails against accidentally widening the reviewed patch.
        patch = Path(__file__).with_name("strict-mul-select.patch").read_text(encoding="utf-8")
        for anchor in ("self.strict_fp_insts()", "self.fast_fp && !strict[mul as usize]",
                       "self.f32_value(zero)?.to_bits() != 0", "f32::is_normal",
                       "self.int_k(opcode) == Some((32, 95))", "Some((32, 0..=2))",
                       "self.int_k(opcode) == Some((32, 96))",
                       "Some(Op::Select(keep, zero, product))"):
            self.assertIn(anchor, patch)
        self.assertEqual(patch.count('"LARP_STRICT_MUL_SELECT"'), 2)
        self.assertNotIn("0x204", patch)


if __name__ == "__main__":
    unittest.main(verbosity=2)
