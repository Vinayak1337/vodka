# Offline frame metrics

Run the complete synthetic CSV → JSONL → summary pipeline from this directory
using Python 3.10+ and its standard library. Nothing launches the renderer,
attaches to a process, reads global settings, or downloads dependencies.

```sh
python -I -B test_frame_metrics.py -v
python -I -B frame_metrics.py fixtures/scene.json --present-csv fixtures/presents.csv | python -I -B frame_metrics.py --jsonl -
```

The fixture has six synthetic events: one origin, one warmup interval, four
measured intervals. Expected median: 2.500001 ms. P95 and P99: 4.000001 ms.
CPU submit, GPU critical path, GPU busy union and peak VRAM are all null.
These are software test values, not results for any application or hardware.

## Use with an existing local capture

Only for the later local phase. Keep the raw files and all outputs outside
the checkout. Copy the **structure** of [scene.json](fixtures/scene.json) to
a new local file and fill in the real conditions, including `source: "local"`,
effective settings, measured count and warmup count. The metadata is a JSON
array containing one object per CSV, in the same acquisition order. It uses
the [run schema](frame-schema.md) without `origin_ns` and `frames`.

Example: four local metadata objects, one per A-B-B-A acquisition. Use distinct,
new output paths. `--output` creates a UTF-8 file exclusively, avoiding
PowerShell redirection encoding differences. Check the exit code before
using an output. No files are created when validation fails.

```powershell
$dir = 'C:\local-trials'
python -I -B frame_metrics.py "$dir\scenes.json" --present-csv "$dir\a1.csv" --present-csv "$dir\b2.csv" --present-csv "$dir\b3.csv" --present-csv "$dir\a4.csv" --output "$dir\runs.jsonl"
if ($LASTEXITCODE -ne 0) { throw 'Import failed' }
python -I -B frame_metrics.py --jsonl --blocks "$dir\runs.jsonl" --output "$dir\summary.json"
if ($LASTEXITCODE -ne 0) { throw 'Reduction failed' }
```

Each JSONL line is one complete run (metadata, origin and frames), not one
frame. Empty lines are errors. Use `--jsonl` without `--blocks` for an unpaired
summary. Without either import or JSONL flags the input is a JSON array of
complete runs. `-` as the metadata or run path reads stdin. CSV paths are
explicit command arguments, never taken from the file's contents.

## Supported CSV contract

The importer accepts a **specific legacy PresentMon-style present-start
dialect**, not arbitrary CSV or every PresentMon version. Check the header
and actual event definition before use. No live capture has been validated.
See the [synthetic CSV](fixtures/presents.csv) for an example. UTF-8 with
optional BOM, comma separators, one header row, standard CSV quoting, period
decimal, no scientific notation. Columns may be reordered; extras are ignored.
Use **one** process and swap chain per file. No row filtering or outlier removal.

| Header | Mapping and rejection rules |
|---|---|
| `ProcessID`, `SwapChainAddress` | Positive decimal process ID and decimal or 0x-prefixed hexadecimal chain. Both must remain constant. Used for validation only; not exported. |
| `Dropped` | Must be 0 for every event. A dropped or unknown presentation rejects the whole run, not just the offending row. |
| `TimeInSeconds` | Nonnegative, strictly increasing present-start timestamp on one clock, at most nine fractional digits. Converted directly to integer nanoseconds. First row → `origin_ns`; every subsequent row → `present_ns`. |
| `MsBetweenPresents` | Positive decimal ms, at most six fractional digits. Must agree with each timestamp difference within 2 µs to allow rounding, never substituted for it. The first event's incoming interval is outside the run and ignored. |
| `FrameIndex` (optional) | Nonnegative integer, consecutive if supplied. Output indices always start at 0 for the first interval. Without source indices, the count and timestamp checks cannot prove that the capture contains no lost events. |

Required number of data records: 1 + warmup_frames + expected_frames. CPU
start times and display times are not present-start times: do not rename
their headers to force acceptance. Present spacing is **not** display latency.
If your capture has different semantics use a separately validated exporter
for the [native schema](frame-schema.md). Do not infer a causal GPU path from
GPU utilization, queue occupancy, summed busy time or present spacing. The
CSV importer never fabricates optional telemetry from such columns.

For comparison controls, visual checks and rollback criteria, see
[local validation](local-validation.md).

For the shader experiment and DXC audit, see [the engineering guide](ENGINEERING.md).
