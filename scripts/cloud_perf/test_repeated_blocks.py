"""Synthetic multi-block CLI fixture. Copy next to frame_metrics.py and run with -I -B."""
import json
from pathlib import Path
import subprocess
import sys
import unittest


SCRIPT = Path(__file__).resolve().with_name("frame_metrics.py")
MS = 1_000_000
PIN = "b41937665944205050d39aca516887a53b2796c9"


def fixture():
    """3 repeated A-A controls, 3 ABBA trials; no capture files or measurements."""
    runs = []
    for block, middle_delta in enumerate((1, -1, 0, -3, -1, -4)):
        for position in range(4):
            middle = position in (1, 2)
            candidate = block >= 3 and middle
            # Linear drift cancels across A-B-B-A. Warmup should never affect tails.
            typical = 20 + position + (middle_delta if middle else 0)
            visual = "fail" if block == 5 and position == 2 else "pass"
            t = origin = (1 << 56) + 11
            frames = []
            for i, dt in enumerate([999] + [typical] * 94 + [typical + 3] * 4 +
                                   [typical + 7, typical + 13]):
                t += MS * dt
                frames.append({
                    "index": i, "present_ns": t,
                    "gpu_intervals_ns": [["graphics", 0, 4 * MS], ["compute", 2 * MS, 5 * MS]],
                    "gpu_critical_ns": None,
                    "cpu_submit_ns": MS if i != 13 else None,
                })
            runs.append(dict(source="synthetic", scene="fixture", build="test",
                             commit=PIN, compiler="mock", driver="mock", hardware="simulated",
                             preset="fixed", toggles={"trial": candidate}, repeat=len(runs) + 1,
                             output_px=[1920, 1080], internal_px=[1920, 1080], scaling="native",
                             frame_generation=False, cap_hz="uncapped", warmup_frames=1,
                             expected_frames=100, visual=visual, origin_ns=origin, frames=frames))
    return runs


def run_cli(runs):
    return subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "--jsonl", "--blocks", "-"],
                          input="".join(json.dumps(row) + "\n" for row in runs),
                          text=True, capture_output=True, timeout=15)


class TrialChecks(unittest.TestCase):
    def test_repeated_trials_and_visual_veto(self):
        result = run_cli(fixture())
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        blocks = data["blocks"]
        self.assertEqual(len(data["rows"]), 24)
        self.assertEqual([b["first_row"] for b in blocks], [0, 4, 8, 12, 16, 20])
        self.assertEqual([b["kind"] for b in blocks], ["control"] * 3 + ["ABBA"] * 3)
        self.assertEqual([b["visual_pass"] for b in blocks], [True] * 5 + [False])
        for stat in ("median_frame_ms", "p95_frame_ms", "p99_frame_ms"):
            deltas = [block[stat + "_delta"] for block in blocks]
            self.assertEqual(deltas, [1, -1, 0, -3, -1, -4])
            # Fixture assertion only. No automatic promotion or significance claim.
            noise = max(abs(x) for x in deltas[:3])
            self.assertGreater(-deltas[3], noise)
            self.assertLessEqual(-deltas[4], noise)
            self.assertFalse(blocks[5]["visual_pass"])  # reject despite faster timing
        first = data["rows"][0]
        self.assertEqual([first[k] for k in ("median_frame_ms", "p95_frame_ms", "p99_frame_ms")],
                         [20, 23, 27])
        for row in data["rows"]:
            self.assertEqual(row["frame_count"], 100)
            self.assertEqual(row["gpu_busy_union_ms"], 5)
            self.assertEqual(row["coverage"], {"gpu_critical_ns": 0, "gpu_intervals_ns": 100,
                                               "vram_bytes": 0, "cpu_submit_ns": 99})
            for name in ("cpu_submit_ms", "gpu_critical_path_ms", "peak_vram_bytes"):
                self.assertIsNone(row[name])

    def test_missing_or_uncertain_visuals_never_pass(self):
        runs = fixture()
        runs[13]["visual"] = None
        runs[17]["visual"] = "uncertain"
        result = run_cli(runs)
        self.assertEqual(result.returncode, 0, result.stderr)
        blocks = json.loads(result.stdout)["blocks"]
        self.assertEqual([b["visual_pass"] for b in blocks], [True] * 3 + [False] * 3)

    def test_late_errors_reject_entire_series(self):
        for kind in ("missing-run", "missing-frame", "bad-clock", "mixed-scene"):
            runs = fixture()
            if kind == "missing-run":
                runs.pop()
            elif kind == "missing-frame":
                runs[-1]["frames"].pop()
            elif kind == "bad-clock":
                runs[-1]["frames"][-1]["present_ns"] = runs[-1]["origin_ns"]
            else:
                runs[-1]["scene"] = "unmatched"
            with self.subTest(kind=kind):
                result = run_cli(runs)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn("error:", result.stderr)


if __name__ == "__main__":
    if sys.argv[1:] == ["--fixture"]:
        for item in fixture():
            print(json.dumps(item))
    else:
        unittest.main()
