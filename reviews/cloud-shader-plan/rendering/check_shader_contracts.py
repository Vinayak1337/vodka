"""Offline graphics evidence only. No renderer, asset access, or shader mutation."""
import argparse
import math
import re
import subprocess
import unittest
from pathlib import Path

PIN = "b41937665944205050d39aca516887a53b2796c9"
SUN = ("693d1d787d4a22eb", "7ec122fc9eedf367", "22f3f0f74693bff9", "221925bf9ed4e06e")
LOCAL = ("96ccb14ef981fd85", "0e64f14fae060d04", "002e93a6cc2aa355",
         "07c93bfb77fecebb", "dbdbf36298727135")
FILTER = ("b1eb5db361c10621", "c07823591d4c66c0")
FLAGS = "f0c91b4d2578f5bf"
REPO = None

# Positive evidence and disqualifiers. No tri-state or integer accepted as a bool.
COMMON = "moving edge disocclusion camera_cut new_surface transition".split()
RULES = {
    "sun": ("far static stable raster_valid depth_match bias_match space_match "
            "cascade_match bounds_ok age_ok filter_match coverage ordering_ok".split(),
            COMMON + "near character vehicle wind_foliage moving_caster".split()),
    "local": ("static stable hit_valid all_occluders_visible coverage ordering_ok "
              "atlas_match twin_match history_match".split(),
              COMMON + "off_screen headlight moving_caster".split()),
    "ssr": ("opaque rough hit same_surface stable color confidence history_valid "
            "available_before_decision reprojection_or_current wave_safe".split(),
            COMMON + "hole glass mirror vehicle_paint wet_road water".split()),
}


def classify(family, facts):
    """A review label never enables substitution or changes any RT decision."""
    if family not in RULES or not isinstance(facts, dict):
        return "original"
    required, blockers = RULES[family]
    if (set(facts) == set(required + blockers)
            and all(facts[k] is True for k in required)
            and all(facts[k] is False for k in blockers)):
        return "review"
    return "original"


def packed(visibility, cls):
    """Model the HLSL's unsigned conversion after +0.5, not ties-to-even."""
    if type(cls) is not int or cls < 0 or not (0 <= visibility <= 1):
        raise ValueError("invalid class or normalized visibility")
    return (int(63 * math.sqrt(visibility) + 0.5) << 2) | min(3, cls)


def twin_pair(own_v, other_v, other_cls, own_on_right):
    """Screen-space checkerboard lane; neighbor copy has class zero."""
    own = packed(own_v, 0)
    other = packed(other_v, other_cls)
    pair = (other, own) if own_on_right else (own, other)
    return {0x140: pair, 0x160: pair}


def filter_address(lane, width, cells, ncols):
    """Footprint model for canonical full (8) and compact (4) variants only."""
    if not 0 <= lane < 64 or width not in (4, 8) or ncols <= 0:
        raise ValueError("invalid footprint")
    row, col = divmod(lane, 8)
    record, local_x = divmod(col, width)
    if cells[record] < 256:
        return None  # no valid atlas block to sample; not an inference about writes
    tile_y, tile_x = divmod(cells[record] - 256, ncols)
    return width * tile_x + local_x, 8 * tile_y + row


def exchange(lane, count, cls):
    """Lane addresses for the class-zero special reduction; not the value filter."""
    if cls != 0 or count <= 10:
        return ()
    y, x = divmod(lane, 8)
    offsets = ((-2, 0), (2, 0), (0, 2), (0, -2),
               (-2, -2), (2, 2), (-2, 2), (2, -2))
    return tuple(8 * min(7, max(0, y + dy)) + min(7, max(0, x + dx)) for dx, dy in offsets)


class Decisions(unittest.TestCase):
    def test_only_complete_positive_evidence(self):
        for family, (req, block) in RULES.items():
            state = {**dict.fromkeys(req, True), **dict.fromkeys(block, False)}
            self.assertEqual(classify(family, state), "review")
            self.assertEqual(classify(family, dict(state, extra=True)), "original")
            for key in state:
                partial = state.copy()
                del partial[key]
                self.assertEqual(classify(family, partial), "original")
                for bad in (not state[key], None, 0, 1, "unknown"):
                    self.assertEqual(classify(family, {**state, key: bad}), "original",
                                     (family, key, bad))
        self.assertEqual(classify("unmapped", {}), "original")

    def test_quad_contributions(self):
        # Reduction includes inactive lanes as zeros; an inactive even lane can
        # still be the writer in a mixed quad. qHas controls output, not qBit.
        for active in range(16):
            for participating in range(16):
                has = [bool((active & participating) & (1 << i)) for i in range(4)]
                bits = [(i << (2 * i)) if active & (1 << i) else 0 for i in range(4)]
                for reduce_in in [has, bits]:
                    across = [v | reduce_in[i ^ 1] for i, v in enumerate(reduce_in)]
                    quad = [v | across[i ^ 2] for i, v in enumerate(across)]
                    expected = any(has) if reduce_in is has else sum(bits)
                    self.assertEqual(quad, [expected] * 4)
                self.assertEqual(any(has), bool(active & participating))


class Atlas(unittest.TestCase):
    def test_all_codes_and_readback(self):
        seen = set()
        for q in range(64):
            for k in range(4):
                byte = packed((q / 63) ** 2, k)
                self.assertEqual(divmod(byte, 4), (q, k))
                self.assertLessEqual(abs(byte / 255 - q / 63), 3 / 255 + 1e-14)
                seen.add(byte)
        self.assertEqual(seen, set(range(256)))
        self.assertEqual(packed(0, 3), 3)  # not the old 192
        self.assertEqual(packed(1, 17), 255)
        self.assertEqual(packed(1, 0), 252)
        self.assertEqual(packed(0.25, 0), 32 << 2)
        for v in (-1, 2, math.inf, math.nan):
            with self.assertRaises(ValueError):
                packed(v, 0)

    def test_pair_paths_and_twins(self):
        for q in range(64):
            v = (q / 63) ** 2
            # Full-res class-zero output at both slots, same as checkerboard own.
            full = {slot: packed(v, 0) for slot in (0x140, 0x160)}
            self.assertEqual(list(full.values()), [4 * q, 4 * q])
            for k in range(4):
                for right in (False, True):
                    twins = twin_pair(v, ((63 - q) / 63) ** 2, k, right)
                    self.assertEqual(twins[0x140], twins[0x160])
                    self.assertEqual(twins[0x140][right], full[0x140])
                    self.assertEqual(twins[0x140][not right], (63 - q) * 4 + k)

    def test_atlas_row_boundary_and_compact_records(self):
        self.assertIsNone(filter_address(0, 8, [255], 3))
        full = {filter_address(i, 8, [258], 3) for i in range(64)}
        self.assertEqual(full, {(x, y) for y in range(8) for x in range(16, 24)})
        compact = {filter_address(i, 4, [258, 259], 3) for i in range(64)}
        self.assertEqual(compact, {(x, y) for y in range(8) for x in range(8, 12)}
                         | {(x, y) for y in range(8, 16) for x in range(4)})
        self.assertEqual(filter_address(3, 4, [258, 259], 3), (11, 0))
        self.assertEqual(filter_address(4, 4, [258, 259], 3), (0, 8))
        with self.assertRaises(ValueError):
            filter_address(0, 8, [256], 0)

    def test_class_zero_special_and_exchange_edges(self):
        self.assertEqual(exchange(0, 10, 0), ())
        self.assertEqual(exchange(0, 11, 1), ())
        self.assertEqual(exchange(0, 11, 0), (0, 2, 16, 0, 0, 18, 16, 2))
        self.assertEqual(exchange(63, 11, 0), (61, 63, 63, 47, 45, 63, 61, 47))
        self.assertIn(5, exchange(3, 11, 0))  # 4-wide records share one group
        for i in range(64):
            self.assertTrue(all(0 <= j < 64 for j in exchange(i, 11, 0)))


class PinnedSource(unittest.TestCase):
    def test_static_evidence(self):
        if REPO is None:
            self.skipTest("pass --repo to check pinned Git objects")
        def git(*args):
            return subprocess.check_output(
                ["git", "--no-replace-objects", "-C", str(REPO), *args], text=True)
        def blob(path):
            src = git("cat-file", "blob", PIN + ":" + path)
            return re.sub(r"//[^\n]*|/\*.*?\*/", "", src, flags=re.S)
        self.assertEqual(git("rev-parse", "HEAD").strip(), PIN)
        base = "shaders/replace/"
        for h in SUN + LOCAL + FILTER + (FLAGS,):
            src = blob(base + h + ".compute.hlsl")
            self.assertRegex(src, r"\[WaveSize\(32\)\]")
            self.assertIn("ResourceDescriptorHeap" if h not in LOCAL[:4] else
                          '#include "trace_shadow_rays.hlsli"', src)
            if h in SUN:
                self.assertEqual(src.count("0xE5u, rq_ray"), 12 if h in SUN[:2] else 0)
                self.assertEqual(src.count("0xA0u, rq_ray"), 6)
                writes = re.findall(r"heap_RWTexture2D_float4.*?\]\s*=", src)
                self.assertEqual(len(writes), 19 if h in SUN[::2] else 31)
            if h in LOCAL + FILTER:
                stores = [line for line in src.splitlines() if "mad(63.0f" in line]
                self.assertTrue(stores)
                self.assertTrue(all("<< 2u) |" in line for line in stores))
                self.assertNotIn(">> 6u) & 3u", src)
            if h in LOCAL:
                self.assertEqual(len(re.findall(r"shadow_rays_trace(?:_at)?\(", src)),
                                 4 if h == LOCAL[-1] else 2)
                for offset in (480, 512, 544, 576, 608, 640, 672):
                    self.assertIn(f"+ {offset}u) >> 5u", src)
            if h in FILTER:
                self.assertIn("GroupMemoryBarrierWithGroupSync()", src)
                self.assertIn("10.0f <", src)
                self.assertEqual(src.count("min(tl_1_288, 999999u)"), 2)
            if h == FLAGS:
                for expression in ("rtFlag = eval_rt_stochastic(", "giFlags |= 4u",
                                   "outHalfQuad[pix >> 1u]", "outGiFlags[pix] = asfloat(giFlags)"):
                    self.assertIn(expression, src)
        helper = blob(base + "trace_shadow_rays.hlsli")
        self.assertEqual(helper.count(".TraceRayInline("), 1)
        self.assertIn("0xD5u, ray", helper)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path)
    REPO = parser.parse_args().repo
    unittest.main(argv=["check_shader_contracts"], verbosity=2)
