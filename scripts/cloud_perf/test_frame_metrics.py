"""Synthetic only. Run: python -I -B test_frame_metrics.py -v"""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("frame_metrics.py")
spec = importlib.util.spec_from_file_location("frame_metrics", SCRIPT)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def trial(deltas=(80, 1, 2, 3, 4), warm=1, repeat=1, variant=False):
    # Use a large integer origin to exercise differencing before float conversion.
    origin = now = 2**57 + 17
    frames = []
    for i, dt in enumerate(deltas):
        now += dt * m.NS
        frames.append({"index": i, "present_ns": now, "cpu_submit_ns": dt * 10_000,
                       "vram_bytes": dt * 4096, "gpu_critical_ns": dt * 100_000,
                       "gpu_intervals_ns": [["graphics", 0, 350_000],
                                            ["async", 250_000, 500_000]]})
    return dict(source="synthetic", scene="fixture", build="test", hardware="simulated",
                compiler="mock", driver="mock", preset="fixed", toggles={"trial": variant},
                commit="b41937665944205050d39aca516887a53b2796c9", repeat=repeat,
                output_px=[1920, 1080], internal_px=[1920, 1080], scaling="native",
                frame_generation=False, cap_hz="uncapped", warmup_frames=warm,
                expected_frames=len(deltas) - warm, visual=None, origin_ns=origin,
                frames=frames)


def abba(control=False):
    return [trial([10 + i] if control or i in (0, 3) else [14 + i], 0,
                  i + 1, not control and i in (1, 2)) for i in range(4)]


def cli(content, *args):
    return subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), *args, "-"],
                          input=content, capture_output=True, text=True, check=False)


class FrameTests(unittest.TestCase):
    def test_warmup_and_intervals(self):
        row = m.summarize(trial())
        self.assertEqual(row["frame_count"], 4)
        self.assertEqual([row[k] for k in m.TIMINGS], [2.5, 4, 4])
        self.assertEqual(row["gpu_critical_path_ms"], 0.25)
        self.assertEqual(row["cpu_submit_ms"], 0.025)
        self.assertEqual(row["peak_vram_bytes"], 4 * 4096)
        self.assertEqual(row["gpu_busy_union_ms"], 0.5)
        self.assertIsNone(row["visual"])

    def test_nearest_rank(self):
        row = m.summarize(trial(range(100, 0, -1), 0))
        self.assertEqual([row[k] for k in m.TIMINGS], [50.5, 95, 99])
        row = m.summarize(trial([1], 0))
        self.assertEqual([row[k] for k in m.TIMINGS], [1, 1, 1])

    def test_absent_critical_path_not_derived_from_queues(self):
        run = trial()
        for frame in run["frames"]:
            del frame["gpu_critical_ns"]
        row = m.summarize(run)
        self.assertEqual(row["gpu_busy_union_ms"], 0.5)
        self.assertIsNone(row["gpu_critical_path_ms"])
        self.assertEqual(row["coverage"]["gpu_critical_ns"], 0)

    def test_partial_telemetry_does_not_bias_values(self):
        run = trial()
        for k in m.OPTIONAL:
            run["frames"][2][k] = None
        row = m.summarize(run)
        self.assertEqual(row["coverage"], dict.fromkeys(m.OPTIONAL, 3))
        for key in ("gpu_critical_path_ms", "cpu_submit_ms", "peak_vram_bytes", "gpu_busy_union_ms"):
            self.assertIsNone(row[key])
        self.assertEqual(row["frame_count"], 4)

    def test_union_overlap_gaps_and_nesting(self):
        self.assertEqual(m.union_ns([["a", 5, 8], ["b", 10, 11], ["c", 0, 6],
                                     ["b", 3, 4], ["d", 5, 8], ["c", 8, 9]]), 10)
        self.assertEqual(m.union_ns([]), 0)
        for bad in ([[1, 2]], [["a", 1, 1]], [["a", 2, 1]], [["b", None, 1]], [["", 1, 2]]):
            with self.assertRaises(ValueError):
                m.union_ns(bad)

    def test_reject_bad_frames(self):
        timestamp = trial()["frames"][1]["present_ns"]
        for change in ({"index": 1}, {"index": 3}, {"index": True}, {"cpu_submit_ns": -1},
                       {"present_ns": None}, {"present_ns": timestamp},
                       {"present_ns": timestamp - 1}, {"present_ns": 2**64},
                       {"vram_bytes": 2.5}, {"gpu_critical_ns": float("nan")}, {"typo": 1}):
            run = trial()
            run["frames"][2].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                m.summarize(run)

    def test_reject_incomplete_or_invalid_header(self):
        for change in ({"origin_ns": -1}, {"expected_frames": 0}, {"warmup_frames": 2},
                       {"frames": trial()["frames"][:-1]}, {"frames": []}, {"commit": "abc"},
                       {"cap_hz": float("inf")}, {"toggles": {"x": 0}}, {"driver": ""},
                       {"output_px": [0, 1080]}, {"visual": "OK"}, {"frame_generation": 0}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                m.summarize(dict(trial(), **change))
        run = trial()
        del run["frames"][1]["present_ns"]
        with self.assertRaises(ValueError):
            m.summarize(run)

    def test_no_pooling_or_duplicates(self):
        with self.assertRaises(ValueError):
            m.reduce_runs([trial(), trial()])
        rows = m.reduce_runs([trial(), trial(variant=True), trial(repeat=2)])["rows"]
        self.assertEqual(len(rows), 3)

    def test_control_and_paired_delta(self):
        for control, delta in ((True, 0), (False, 4)):
            result = m.reduce_runs(abba(control), True)["blocks"][0]
            self.assertEqual(result["kind"], "control" if control else "ABBA")
            self.assertFalse(result["visual_pass"])
            for key in m.TIMINGS:
                self.assertEqual(result[key + "_delta"], delta)

    def test_reject_unmatched_block(self):
        for change in ({"scene": "other"}, {"driver": "changed"}, {"build": "other"},
                       {"repeat": 5}, {"internal_px": [1280, 720]}):
            runs = abba()
            runs[1].update(change)
            with self.assertRaises(ValueError):
                m.reduce_runs(runs, True)
        with self.assertRaises(ValueError):
            m.reduce_runs(abba()[:-1], True)

    def test_cli(self):
        good = cli(json.dumps(abba()), "--blocks")
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(len(json.loads(good.stdout)["rows"]), 4)
        for bad in ('[{"build":"a","build":"b"}]', "[]", '[{"a":', json.dumps([trial(), {}])):
            result = cli(bad)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")


FIXTURES = SCRIPT.parent / "fixtures"
CSV_FILE = FIXTURES / "presents.csv"
SCENE = (FIXTURES / "scene.json").read_text(encoding="utf-8")


class CaptureTests(unittest.TestCase):
    def test_fixture_pipeline(self):
        imported = cli(SCENE, "--present-csv", CSV_FILE)
        self.assertEqual(imported.returncode, 0, imported.stderr)
        run = json.loads(imported.stdout)
        self.assertEqual(run["origin_ns"], 1_000_000_000)
        self.assertEqual(run["frames"][-1], {"index": 4, "present_ns": 1_090_000_004})
        for ignored in ("fixture, synthetic", "ProcessID", "SwapChainAddress", "GPUBusy"):
            self.assertNotIn(ignored, imported.stdout)
        summary = cli(imported.stdout, "--jsonl")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        row = json.loads(summary.stdout)["rows"][0]
        self.assertEqual(row["frame_count"], 4)
        self.assertEqual(row["median_frame_ms"], 2.500001)
        self.assertEqual(row["p99_frame_ms"], 4.000001)
        self.assertIsNone(row["gpu_critical_path_ms"])
        self.assertIsNone(row["cpu_submit_ms"])
        self.assertEqual(row["coverage"], dict.fromkeys(m.OPTIONAL, 0))

    def test_import_four_runs_and_compare(self):
        metadata = [dict(json.loads(SCENE)[0], repeat=i, toggles={"trial": i in (2, 3)})
                    for i in range(1, 5)]
        result = cli(json.dumps(metadata), *(["--present-csv", CSV_FILE] * 4))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), 4)
        paired = cli(result.stdout, "--jsonl", "--blocks")
        self.assertEqual(paired.returncode, 0, paired.stderr)
        block = json.loads(paired.stdout)["blocks"][0]
        self.assertEqual(block["kind"], "ABBA")
        self.assertEqual(block["median_frame_ms_delta"], 0)
        self.assertFalse(block["visual_pass"])

    def test_capture_cannot_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "runs.jsonl"
            args = ["--present-csv", CSV_FILE, "--output", output]
            self.assertEqual(cli(SCENE, *args).returncode, 0)
            saved = output.read_bytes()
            self.assertEqual(cli(SCENE, *args).returncode, 2)
            self.assertEqual(output.read_bytes(), saved)
            self.assertEqual(cli(saved.decode("utf-8"), "--jsonl").returncode, 0)

    def test_reject_ambiguous_and_truncated_capture(self):
        fixture = CSV_FILE.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "capture.csv"
            for old, new in (("GPUBusy", "Dropped"), ("TimeInSeconds", "CPUStartTime"),
                             ("0xA,0,1.08", "0xA,1,1.08"), ("13,0xA,0,1.08", "14,0xA,0,1.08"),
                             ("0xA,0,1.08", "0xB,0,1.08"), ("1.080000000", "1.000000000"),
                             ("1.080000000", "NaN"), ("1.080000000", "1.0800000001"),
                             ("2.000001", "1.000001"), (",103,", ",104,"), (",103,", ",,103,")):
                source.write_text(fixture.replace(old, new, 1), encoding="utf-8-sig")
                with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                    m.capture(source, json.loads(SCENE)[0])
            source.write_text("\n".join(fixture.splitlines()[:-1]), encoding="utf-8")
            rejected = cli(SCENE, "--present-csv", source)
            self.assertEqual(rejected.returncode, 2)
            self.assertEqual(rejected.stdout, "")

    def test_unknown_telemetry_and_optional_index(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "minimal.csv"
            source.write_text("TimeInSeconds,ProcessID,SwapChainAddress,Dropped,MsBetweenPresents\n"
                              "1,4,0xC0,0,\n1.001,4,0xC0,0,1.001\n", encoding="utf-8-sig")
            meta = dict(json.loads(SCENE)[0], expected_frames=1, warmup_frames=0)
            run = m.capture(source, meta)
            self.assertEqual(m.summarize(run)["median_frame_ms"], 1)

    def test_reject_wrong_count_malformed_or_mixed_modes(self):
        for contents, args in [
            (SCENE, ["--present-csv", CSV_FILE, "--present-csv", CSV_FILE]),
            (SCENE, ["--present-csv", CSV_FILE, "--blocks"]),
            (SCENE, ["--present-csv", CSV_FILE, "--jsonl"]),
            (json.dumps(trial()) + "\n\n", ["--jsonl"]),
            (json.dumps(trial()) + "\n{", ["--jsonl"]),
        ]:
            result = cli(contents, *args)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")

    def test_equivalent_numeric_caps_not_distinct_runs(self):
        with self.assertRaises(ValueError):
            m.reduce_runs([dict(trial(), cap_hz=60.0), dict(trial(), cap_hz=60)])


if __name__ == "__main__":
    if sys.argv[1:] == ["--example"]:
        print(json.dumps(abba(), indent=2))
    else:
        unittest.main()
