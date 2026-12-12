"""Offline counterexamples for a proposed broader legacy-multiply fast path.

This is a model of the pinned lowering, not emitted DXIL. No dependencies.
Run: python3 -I -B test_legacy_mul.py
"""
from itertools import product
from math import copysign, inf, isnan
from struct import pack, unpack
import unittest


SIGN, INF, MIN_NORMAL = 0x80000000, 0x7F800000, 0x00800000
PZ, NZ, TWO, NEG_TWO = 0, SIGN, 0x40000000, 0xC0000000
CLASS_OPS = ("v_cmp_class_f16", "v_cmpx_class_f16",
             "v_cmp_class_f32", "v_cmpx_class_f32")


def cls(bits, width):
    """Ten classes in emit_float_class order; do not quiet signalling NaNs."""
    mant, exp = {16: (10, 5), 32: (23, 8)}[width]
    neg = bits >> (width - 1)
    exponent = (bits >> mant) & ((1 << exp) - 1)
    fraction = bits & ((1 << mant) - 1)
    if exponent == (1 << exp) - 1:
        if fraction:
            return int(bool(fraction & (1 << (mant - 1))))
        return 2 if neg else 9
    if not exponent:
        return (4 if neg else 7) if fraction else (5 if neg else 6)
    return 3 if neg else 8


def compare(op, x, mask, active):
    """One lane, unmodified sources: return (observed predicate, next EXEC)."""
    assert op in CLASS_OPS
    predicate = active and bool(mask & (1 << cls(x, int(op[-2:]))))
    return predicate, predicate if op.startswith("v_cmpx_") else active


def f32(bits):
    return unpack(">f", pack(">I", bits))[0]


def word(value):
    try:
        return unpack(">I", pack(">f", value))[0]
    except OverflowError:
        return INF | (SIGN if value < 0 else 0)


def flush(bits, enabled):
    return (bits & SIGN) if enabled and (bits & ~SIGN) < MIN_NORMAL else bits


def pair(a, b, cmp_flush=False, mul_flush=False):
    """Return (guarded, bare) f32 bit patterns; assume signed FTZ when set."""
    operands = (a, b)
    x, y = (f32(flush(v, mul_flush)) for v in operands)
    bare = flush(word(x * y), mul_flush)
    # lower.rs:40-68: OEQ excludes NaNs and includes either sign of zero.
    zero = any((flush(v, cmp_flush) & ~SIGN) == 0 for v in operands)
    return PZ if zero else bare, bare


def reciprocal_zero(v):
    assert v in (PZ, NZ)
    return word(copysign(inf, f32(v)))


def suspect(expr, depth=3):
    """Relevant subset of bitcode.rs:499-545; intentionally NOT a proof."""
    kind, *args = expr
    if kind == "constant":
        return (args[0] & ~SIGN) >= INF
    if kind in {"divide", "log", "rsqrt", "exp"}:
        return True
    if depth and kind in {"select", "phi", "bitcast", "abs", "neg"}:
        return any(suspect(child, depth - 1) for child in args)
    # Loads, unknown producers and joins beyond the search budget fall through.
    return False


def newly_exposed(masks, a, b, *, enabled=True, same_src=False):
    """Model ignoring only constant 0x204 compares, not an inspected PR diff."""
    return (enabled and not same_src and bool(masks)
            and all(m == 0x204 for m in masks)
            and not suspect(a) and not suspect(b))


def programs():
    """Each row has exactly one class operation and one two-source mul site."""
    z, n, p, i = (("constant", x) for x in (PZ, NEG_TWO, TWO, INF))
    # A phi/select is sampled on one incoming edge at a time. Arms are pairs
    # of concrete f32 words with separate source expressions at the site.
    for op in CLASS_OPS:
        for mask in (0x204, 0x060, None):  # None = runtime, even when 0x204
            for name, a, b, values in (
                ("normal", p, n, [(TWO, NEG_TWO)]),
                ("+zero", z, n, [(PZ, NEG_TWO)]),
                ("-zero", ("constant", NZ), p, [(NZ, TWO)]),
                ("select", ("select", p, z), n, [(TWO, NEG_TWO), (PZ, NEG_TWO)]),
                ("phi", ("phi", z, p), n, [(PZ, NEG_TWO), (TWO, NEG_TWO)]),
                ("known Inf", i, z, [(INF, PZ)]),
                ("input", ("load",), z, [(INF, PZ), (0x7FC00001, PZ)]),
                ("deep", ("abs", ("abs", ("abs", ("phi", i, p)))), z,
                 [(INF, PZ), (TWO, PZ)]),
            ):
                yield op, mask, name, a, b, values


def site_counts():
    total = exposed = disproven = 0
    for op, mask, _, a, b, values in programs():
        total += 1
        if not newly_exposed([mask], a, b):
            continue
        exposed += 1
        # An independent infinity compare keeps the lane live even for CMPX.
        x = 0x7C00 if op.endswith("16") else INF
        _, live = compare(op, x, mask, True)
        if live and any(old != new for old, new in (pair(*args) for args in values)):
            disproven += 1
    return total, exposed, disproven


class LegacyTests(unittest.TestCase):
    def test_guard_changes_observable_zero_sign_in_both_orders(self):
        for a, b in ((PZ, NEG_TWO), (NZ, TWO), (NZ, PZ)):
            for x, y in ((a, b), (b, a)):
                old, new = pair(x, y)
                self.assertEqual((old, new), (PZ, NZ))
                self.assertEqual((reciprocal_zero(old), reciprocal_zero(new)),
                                 (0x7F800000, 0xFF800000))
                # Unfused MAC/MAD: even an addition can retain the distinction.
                self.assertEqual([word(f32(v) + f32(NZ)) for v in (old, new)],
                                 [PZ, NZ])
        self.assertEqual(pair(NZ, NEG_TWO), (PZ, PZ))

    def test_nonfinite_times_zero_including_unknown_load(self):
        for special, zero in product((INF, INF | SIGN, 0x7FC01000, 0x7F800001),
                                     (PZ, NZ)):
            for a, b in ((special, zero), (zero, special)):
                guarded, bare = pair(a, b)
                self.assertEqual(guarded, PZ)
                self.assertTrue(isnan(f32(bare)))  # no NaN payload promise
        self.assertFalse(suspect(("load",)))
        self.assertTrue(suspect(("constant", INF)))

    def test_denormal_compare_and_arithmetic_modes(self):
        self.assertEqual(pair(1, NEG_TWO), (0x80000002, 0x80000002))
        self.assertEqual(pair(1, NEG_TWO, True, False), (PZ, 0x80000002))
        self.assertEqual(pair(1, NEG_TWO, False, True), (NZ, NZ))
        self.assertEqual(pair(1, NEG_TWO, True, True), (PZ, NZ))
        # Even two finite normal inputs can produce a subnormal; FTZ matters.
        self.assertEqual(pair(MIN_NORMAL, 0x3F000000), (0x400000, 0x400000))
        self.assertEqual(pair(MIN_NORMAL, 0x3F000000, True, True), (PZ, PZ))

    def test_all_class_masks_and_exec(self):
        for op in CLASS_OPS:
            cases = ((0x7C01, 0x7E01, 0xFC00, 0xBC00, 0x8001, 0x8000,
                      0, 1, 0x3C00, 0x7C00) if op.endswith("16") else
                     (0x7F800001, 0x7FC00001, SIGN | INF, NEG_TWO, SIGN | 1,
                      NZ, PZ, 1, TWO, INF))
            for index, x in enumerate(cases):
                for mask in range(1024):
                    wanted = bool(mask & (1 << index))
                    self.assertEqual(compare(op, x, mask, True),
                                     (wanted, wanted if "cmpx" in op else True))
                    self.assertEqual(compare(op, x, mask, False), (False, False))
            # The class predicate on the two product zeros agrees for 0x204;
            # their sign bits and a runtime zero-specific mask disagree.
            negzero = cases[5]
            self.assertEqual(compare(op, 0, 0x204, True),
                             compare(op, negzero, 0x204, True))
            self.assertNotEqual(compare(op, 0, 0x020, True),
                                compare(op, negzero, 0x020, True))

    def test_depth_limit_and_dynamic_masks(self):
        a, b = ("constant", PZ), ("constant", NEG_TWO)
        for masks in ([], [None], [0x060], [0x204, None], [0x204, 0x020]):
            self.assertFalse(newly_exposed(masks, a, b))
        self.assertFalse(newly_exposed([0x204], a, b, same_src=True))
        self.assertFalse(newly_exposed([0x204], a, b, enabled=False))
        for join in ("phi", "select"):
            for source in (("constant", INF), ("divide",), ("rsqrt",)):
                near = ("bitcast", ("neg", (join, a, source)))
                self.assertTrue(suspect(near))
                self.assertFalse(suspect(("abs", near)))

    def test_model_site_count(self):
        self.assertEqual(site_counts(), (96, 28, 24))

    def test_positive_control_same_source_and_proven_nonzero(self):
        normals = [TWO, NEG_TWO, MIN_NORMAL, 0x7F7FFFFF, 0xC1234567]
        for cmp_flush, mul_flush in product((True, False), repeat=2):
            for a, b in product(normals, repeat=2):
                old, new = pair(a, b, cmp_flush, mul_flush)
                self.assertEqual(old, new)
            for x in normals + [PZ, NZ, 1, SIGN | 1, INF, SIGN | INF]:
                old, new = pair(x, x, cmp_flush, mul_flush)
                self.assertEqual(old, new)


if __name__ == "__main__":
    print("synthetic sites / newly exposed / disproven:", *site_counts(), flush=True)
    unittest.main(verbosity=2)
