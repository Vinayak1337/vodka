"""Offline JSON frame-interval reduction. Python 3.10+, standard library only."""
import argparse
import csv
from pathlib import Path
import json
import re
import statistics
import sys

LABELS = {"scene", "build", "compiler", "driver", "hardware", "preset", "scaling"}
KEYS = LABELS | {
    "source", "commit", "toggles", "repeat", "output_px", "internal_px",
    "frame_generation", "cap_hz", "warmup_frames", "expected_frames",
    "visual", "origin_ns", "frames",
}
OPTIONAL = {"cpu_submit_ns", "gpu_critical_ns", "gpu_intervals_ns", "vram_bytes"}
TIMINGS = ("median_frame_ms", "p95_frame_ms", "p99_frame_ms")
NS = 1_000_000


def require(condition, message):
    if not condition:
        raise ValueError(message)


def count(x, name, minimum=0):
    require(type(x) is int and minimum <= x < 2**64, f"invalid {name}")
    return x


def label(x):
    return type(x) is str and x.strip() != ""


def union_ns(intervals):
    """Duration covered on one calibrated GPU clock. Never a dependency path."""
    require(isinstance(intervals, list), "expected queue intervals")
    spans = []
    for interval in intervals:
        require(isinstance(interval, list) and len(interval) == 3, "bad interval")
        queue, start, end = interval
        require(label(queue), "missing queue")
        require(count(start, "start") < count(end, "end"), "empty/reversed interval")
        spans.append((start, end))
    busy = right = 0
    for start, end in sorted(spans):
        busy += max(0, end - max(right, start))
        right = max(right, end)
    return busy


def check_header(run):
    require(isinstance(run, dict) and set(run) == KEYS, "invalid run fields")
    require(all(label(run[k]) for k in LABELS), "missing build or conditions")
    require(run["source"] in ("synthetic", "local"), "bad source")
    require(isinstance(run["commit"], str) and
            re.fullmatch("[0-9a-f]{40}", run["commit"]), "expected full commit")
    switches = run["toggles"]
    require(isinstance(switches, dict) and all(
        label(k) and type(v) is bool for k, v in switches.items()), "invalid toggles")
    for k in ("output_px", "internal_px"):
        size = run[k]
        require(isinstance(size, list) and len(size) == 2, f"bad {k}")
        for n in size:
            count(n, k, 1)
    require(type(run["frame_generation"]) is bool, "bad frame_generation")
    cap = run["cap_hz"]
    require(cap in (None, "uncapped") or
            (type(cap) in (float, int) and 0 < cap < float("inf")), "bad cap_hz")
    require(run["visual"] in (None, "pass", "fail", "uncertain"), "bad visual")
    count(run["repeat"], "repeat", 1)
    warm = count(run["warmup_frames"], "warmup_frames")
    n = count(run["expected_frames"], "expected_frames", 1)
    require(isinstance(run["frames"], list) and len(run["frames"]) == warm + n,
            "incomplete or extra frames")


def summarize(run):
    check_header(run)
    row = {k: v for k, v in run.items() if k not in ("origin_ns", "frames")}
    last = count(run["origin_ns"], "origin_ns")
    durations = []
    values = {k: [] for k in sorted(OPTIONAL)}
    for i, frame in enumerate(run["frames"]):
        require(isinstance(frame, dict) and {"index", "present_ns"} <= set(frame)
                <= OPTIONAL | {"index", "present_ns"}, f"bad frame {i}")
        require(count(frame["index"], "index") == i, f"gap or reorder at {i}")
        end = count(frame["present_ns"], "present_ns")
        require(end > last, f"non-increasing timestamp at {i}")
        measured = i >= run["warmup_frames"]
        if measured:
            durations.append(end - last)
        last = end
        for k, series in values.items():
            if frame.get(k) is not None:
                value = union_ns(frame[k]) if k == "gpu_intervals_ns" else count(frame[k], k)
                if measured:
                    series.append(value)

    durations.sort()
    n = len(durations)
    row["frame_count"] = n
    row[TIMINGS[0]] = statistics.median(durations) / NS
    for percentile, key in zip((95, 99), TIMINGS[1:]):
        row[key] = durations[(percentile * n - 1) // 100] / NS  # nearest rank
    row["coverage"] = {k: len(series) for k, series in values.items()}
    for raw, out in (("cpu_submit_ns", "cpu_submit_ms"),
                     ("gpu_critical_ns", "gpu_critical_path_ms"),
                     ("gpu_intervals_ns", "gpu_busy_union_ms")):
        row[out] = statistics.median(values[raw]) / NS if len(values[raw]) == n else None
    vram = values["vram_bytes"]
    row["peak_vram_bytes"] = max(vram) if len(vram) == n else None
    return row


def blocks(rows):
    """Paired deltas, not a significance test. A-A control blocks are allowed."""
    require(len(rows) % 4 == 0, "expected complete four-run blocks")
    result = []
    for start in range(0, len(rows), 4):
        group = rows[start:start + 4]
        common = KEYS - {"build", "toggles", "commit", "repeat", "visual",
                         "origin_ns", "frames"}
        require(all(r[k] == group[0][k] for r in group for k in common),
                "unmatched scene or conditions")
        require(group[0]["cap_hz"] is not None, "unknown pacing cap")
        order = [r["repeat"] for r in group]
        require(order == list(range(order[0], order[0] + 4)), "non-consecutive runs")
        ids = [(r["build"], r["commit"], r["toggles"]) for r in group]
        require(ids[0] == ids[3] and ids[1] == ids[2], "not A-B-B-A")
        entry = {"first_row": start, "kind": "control" if ids[0] == ids[1] else "ABBA",
                 "visual_pass": all(r["visual"] == "pass" for r in group)}
        for k in TIMINGS:
            a, b, c, d = [r[k] for r in group]
            entry[k + "_delta"] = ((b - a) + (c - d)) / 2
        result.append(entry)
    return result


def reduce_runs(runs, paired=False):
    require(isinstance(runs, list) and runs, "expected a nonempty JSON array")
    rows, seen = [], set()
    for i, run in enumerate(runs):
        try:
            row = summarize(run)
        except ValueError as exc:
            raise ValueError(f"run {i}: {exc}") from exc
        # A 60.0 Hz cap and 60 Hz cap describe the same experiment.
        identity = {k: row[k] for k in KEYS - {
            "frames", "origin_ns", "visual", "warmup_frames", "expected_frames"
        }}
        if isinstance(identity["cap_hz"], float) and identity["cap_hz"].is_integer():
            identity["cap_hz"] = int(identity["cap_hz"])
        key = json.dumps(identity, sort_keys=True)
        require(key not in seen, f"duplicate run {i}")
        seen.add(key)
        rows.append(row)
    result = {"rows": rows}
    if paired:
        result["blocks"] = blocks(rows)
    return result


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def decimal_ns(text, places):
    """Parse a nonnegative timestamp without an intermediate floating point value."""
    require(re.fullmatch(r"[0-9]{1,20}(?:[.][0-9]{1," + str(places) + "})?", text),
            "missing, negative, or unsupported decimal timestamp")
    whole, _, fraction = text.partition(".")
    return count(int(whole) * 10**places + int(fraction.ljust(places, "0")), "timestamp")


def capture(path, metadata):
    """Strict single-process, single-chain PresentMon-style present-start CSV."""
    require(isinstance(metadata, dict) and set(metadata) == KEYS - {"origin_ns", "frames"},
            "expected metadata without origin_ns or frames")
    required = {"TimeInSeconds", "ProcessID", "SwapChainAddress", "Dropped", "MsBetweenPresents"}
    frames = []
    previous = origin = identity = sequence = None
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = [name.strip() for name in next(reader, [])]
        require(required <= set(header) and len(set(header)) == len(header) and all(header),
                "missing or duplicate CSV header; see README.md for the exact dialect")
        for fields in reader:
            line = reader.line_num
            require(len(fields) == len(header), f"CSV line {line}: wrong field count")
            row = dict(zip(header, (cell.strip() for cell in fields)))
            try:
                pair = row["ProcessID"], row["SwapChainAddress"]
                require(re.fullmatch(r"[0-9]+", pair[0]) and int(pair[0]) > 0 and
                        re.fullmatch(r"(?:0[xX][0-9a-fA-F]+|[0-9]+)", pair[1]),
                        "bad process or swap chain")
                require(identity is None or pair == identity, "mixed processes or swap chains")
                identity = pair
                require(row["Dropped"] == "0", "dropped or unknown presentation")
                if "FrameIndex" in row:
                    require(re.fullmatch("[0-9]+", row["FrameIndex"]), "invalid sequence")
                    index = count(int(row["FrameIndex"]), "FrameIndex")
                    require(sequence is None or index == sequence + 1, "frame sequence gap")
                    sequence = index
                end = decimal_ns(row["TimeInSeconds"], 9)
                if previous is None:
                    # The first event establishes the origin. Its incoming interval
                    # is outside this recording and cannot be counted.
                    origin = end
                else:
                    delta = decimal_ns(row["MsBetweenPresents"], 6)
                    require(end > previous and delta > 0, "nonpositive interval")
                    # Allow up to 2 microseconds for independent CSV rounding.
                    require(abs(end - previous - delta) <= 2_000, "inconsistent present interval")
                    frames.append({"index": len(frames), "present_ns": end})
                previous = end
            except ValueError as error:
                raise ValueError(f"CSV line {line}: {error}") from error
    require(origin is not None, "empty capture")
    return dict(metadata, origin_ns=origin, frames=frames)


def run_cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=argparse.FileType("r", encoding="utf-8-sig"),
                        help="JSON runs, metadata array for import, or '-' for stdin")
    parser.add_argument("--blocks", action="store_true", help="compare ordered A-B-B-A runs")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--jsonl", action="store_true", help="read one run per line")
    mode.add_argument("--present-csv", action="append", type=Path, metavar="FILE",
                      help="import a CSV per metadata row in order; emit JSONL instead of a summary")
    parser.add_argument("--output", type=Path, help="create a new UTF-8 file instead of stdout")
    args = parser.parse_args()
    try:
        with args.input as stream:
            if args.jsonl:
                runs = [json.loads(line, object_pairs_hook=unique) for line in stream]
            else:
                runs = json.load(stream, object_pairs_hook=unique)
        if args.present_csv:
            require(not args.blocks, "use --blocks with the resulting JSONL, not while importing")
            require(isinstance(runs, list) and len(runs) == len(args.present_csv),
                    "expected one metadata row per --present-csv")
            runs = [capture(path, run) for path, run in zip(args.present_csv, runs)]
            reduce_runs(runs)  # Enforce schema, sample counts and uniqueness before any output.
            result = "\n".join(json.dumps(run, allow_nan=False) for run in runs)
        else:
            result = json.dumps(reduce_runs(runs, args.blocks), allow_nan=False, indent=2)
        if args.output:
            with args.output.open("x", encoding="utf-8", newline="\n") as output:
                output.write(result + "\n")
        else:
            print(result)
    except (OSError, ValueError, csv.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    run_cli()
