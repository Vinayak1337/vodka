"""Synthetic binding and binary16 screens only. No descriptor or shader changes."""
from bisect import bisect_left
from dataclasses import dataclass, replace
from fractions import Fraction
from itertools import product
from operator import add, sub, mul
from struct import pack, unpack
import unittest


@dataclass(frozen=True)
class Read:
    kind: str
    host_va: int
    view_bytes: int
    last_byte_exclusive: int
    existing_dwords: int
    static: bool
    immutable: bool
    gpu_written: bool
    lifetime_proven: bool
    invalidation_proven: bool
    replacement_compatible: bool
    layout_proven: bool


def screen(v):
    """Conservative policy: retain the table, budget a new root descriptor."""
    if v.kind not in ("raw_srv", "cbv"):
        return "descriptor: unsupported view"
    if not all(flag is True for flag in
               (v.static, v.immutable, v.lifetime_proven, v.invalidation_proven,
                v.replacement_compatible, v.layout_proven)) or v.gpu_written is not False:
        return "descriptor: missing or unsafe evidence"
    nums = (v.host_va, v.view_bytes, v.last_byte_exclusive, v.existing_dwords)
    if not all(type(n) is int for n in nums):
        return "descriptor: unknown quantity"
    if not (0 < v.host_va < 2**64 and
            0 < v.last_byte_exclusive <= v.view_bytes <= 2**64 - v.host_va):
        return "descriptor: unbounded or invalid range"
    if v.kind == "cbv" and v.view_bytes > 65536:
        return "descriptor: CBV extent"
    if v.host_va % (256 if v.kind == "cbv" else 16):
        return "descriptor: alignment"
    if not 0 <= v.existing_dwords <= 62:
        return "descriptor: signature budget"
    return "review only"


GOOD = Read("raw_srv", 0x10000, 1024, 512, 62, True, True, False,
            True, True, True, True)
EXAMPLES = {
    "aligned raw SRV": GOOD,
    "aligned CBV": replace(GOOD, kind="cbv"),
    "dynamic index": replace(GOOD, static=False),
    "GPU producer": replace(GOOD, gpu_written=True),
    "lifetime unknown": replace(GOOD, lifetime_proven=None),
    "out of bounds": replace(GOOD, last_byte_exclusive=1025),
    "CBV at +16": replace(GOOD, kind="cbv", host_va=0x10010),
    "no budget": replace(GOOD, existing_dwords=63),
}


class BindingTests(unittest.TestCase):
    def test_evidence(self):
        for kind in ("raw_srv", "cbv"):
            view = replace(GOOD, kind=kind)
            self.assertEqual(screen(view), "review only")
            for key in ("static", "immutable", "lifetime_proven", "invalidation_proven",
                        "replacement_compatible", "layout_proven", "gpu_written"):
                for bad in (None, not getattr(view, key), 1):
                    self.assertTrue(screen(replace(view, **{key: bad})).startswith("descriptor:"))
            for key in ("host_va", "view_bytes", "last_byte_exclusive", "existing_dwords"):
                for bad in (None, -1, True):
                    self.assertTrue(screen(replace(view, **{key: bad})).startswith("descriptor:"))

    def test_layout_and_budget(self):
        for case in (replace(GOOD, kind="texture"), replace(GOOD, kind="cbv", view_bytes=65537),
                     replace(GOOD, host_va=2**64 - 16), replace(GOOD, host_va=0),
                     replace(GOOD, last_byte_exclusive=0), replace(GOOD, host_va=0x10008),
                     replace(GOOD, existing_dwords=64)):
            self.assertTrue(screen(case).startswith("descriptor:"))
        self.assertEqual(screen(replace(GOOD, host_va=0x10010)), "review only")
        self.assertEqual(sum(screen(v) == "review only" for v in EXAMPLES.values()), 2)


def half(h):
    return unpack(">e", pack(">H", h))[0]


def rounded(x):
    """Reference via host binary16 packing, nearest-even; inputs fit binary64."""
    try:
        return unpack(">H", pack(">e", x))[0]
    except OverflowError:
        return 0x7C00 if x > 0 else 0xFC00


def fraction(h):
    """Independent exact finite binary16 decode."""
    sign = -1 if h & 0x8000 else 1
    e, m = (h >> 10) & 31, h & 1023
    assert e != 31
    return sign * Fraction(m + (1024 if e else 0), 1 << (25 - max(1, e))) if e <= 25 \
        else sign * Fraction((m + 1024) << (e - 25))


POSITIVE = [fraction(n) for n in range(0x7C00)]


def encode(q, rtz=False):
    """Round an exact, signed rational to half. Zero sign tested separately."""
    sign = 0x8000 if q < 0 else 0
    x = abs(q)
    i = bisect_left(POSITIVE, x)
    if i == len(POSITIVE):
        return sign | (0x7BFF if rtz or x < 65520 else 0x7C00)
    if POSITIVE[i] != x:
        lo, hi = x - POSITIVE[i - 1], POSITIVE[i] - x
        if rtz or lo < hi or (lo == hi and i & 1):
            i -= 1
    return sign | i


class HalfTests(unittest.TestCase):
    def test_finite_roundtrip_and_nonfinite_classes(self):
        for h in range(65536):
            if h & 0x7C00 != 0x7C00:
                self.assertEqual(rounded(half(h)), h)
                self.assertEqual(fraction(h), half(h))
            else:
                x = rounded(half(h))
                self.assertEqual(x & 0x7C00, 0x7C00)
                self.assertEqual(bool(x & 1023), bool(h & 1023))  # no NaN payload claim

    def test_exact_binary16_oracle_vs_wide_then_narrow(self):
        words = [0x0001, 0x03FF, 0x0400, 0x3555, 0x3800, 0x3BFF,
                 0x3C00, 0x3C01, 0x4000, 0x7BFF]
        words += [h | 0x8000 for h in words]
        for a, b, op in product(words, words, (add, sub, mul)):
            exact = op(fraction(a), fraction(b))
            as_f32 = unpack(">f", pack(">f", op(half(a), half(b))))[0]
            self.assertEqual(rounded(as_f32), encode(exact), (hex(a), hex(b), op))

    def test_rounding_denormals_conversion_and_contraction(self):
        self.assertEqual(rounded(half(0x8000) * 2), 0x8000)
        self.assertEqual(rounded(half(1) * 1), 1)  # FTZ would give 0
        self.assertEqual(rounded(half(0x400) - half(0x3FF)), 1)
        self.assertEqual(encode(Fraction(1) + Fraction(1, 2048)), 0x3C00)
        tie = Fraction(1) + Fraction(3, 2048)
        self.assertEqual((encode(tie), encode(tie, True)), (0x3C02, 0x3C01))
        self.assertEqual((encode(-tie), encode(-tie, True)), (0xBC02, 0xBC01))
        self.assertEqual((encode(65520), encode(65520, True)), (0x7C00, 0x7BFF))
        a, b = fraction(0x3C01), fraction(0x3BFE)
        split = encode(fraction(encode(a*b)) - 1)
        fused = encode(a*b - 1)
        self.assertEqual((split, fused), (0, 0x8010))


if __name__ == "__main__":
    for name, view in EXAMPLES.items():
        print(f"{name}: {screen(view)}", flush=True)
    unittest.main(verbosity=2)
