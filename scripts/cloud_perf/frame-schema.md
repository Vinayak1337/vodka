# Frame comparison protocol, v1

**Status: ready for local data collection; synthetic tests only.** No telemetry,
captures, binaries or game assets are in this folder. The reducer reads JSON
and writes JSON. It never launches or instruments the renderer. Use Python
3.10+ with the standard library. From this folder:

```sh
python -I -B test_frame_metrics.py -v
python -I -B test_frame_metrics.py --example | python -I -B frame_metrics.py --blocks -
python -I -B frame_metrics.py --blocks trials.json --output summary.json
```

The middle command uses a deliberate artificial B slowdown to test signs,
not measurements. The last command is for a separate, **local-only** phase;
use new output paths outside the source tree. Drop `--blocks` to reduce
unpaired runs. Record measurement and profiler versions with the trial notes.

## Input: UTF-8 JSON array of runs or one run per line with `--jsonl`

For offline CSV ingestion and the example fixture, see the [tool guide](README.md).

Each run needs all fields below. Keep one row per scene, build, configuration,
resolution pair and repeat. Use a monotonically increasing repeat number in
acquisition order, including A-A controls. A missing required field, a duplicate
run identity, extra field, repeated JSON key, malformed sample or truncated
run rejects the entire file (exit 2, no partial rows). Do not compress away
dropped frames or discard slow frames. Recollect a rejected run.

| Keys | Contract |
|---|---|
| `source` | `synthetic` or `local`. Never combine either in the same block. |
| `scene`, `hardware`, `preset` | Nonempty stable labels covering route, camera, weather, GPU/CPU, power state and graphics profile. No personal paths or machine IDs. |
| `build`, `commit`, `compiler`, `driver` | Unique build ID (include patch ID for dirty builds), full lowercase 40-digit source SHA, exact compiler/SDK/DXC versions, driver version. |
| `toggles`, `repeat` | Object mapping names to actual booleans (record disabled switches too); positive integer run number. |
| `output_px`, `internal_px`, `scaling`, `frame_generation` | Two fixed positive integer [width, height] arrays, scaling mode string, boolean. Verify effective internal size, not just requested settings. |
| `cap_hz` | Finite positive number, `"uncapped"`, or null for unknown. Unknown disallows paired comparisons. Record VSync and any external cap in preset notes. |
| `warmup_frames`, `expected_frames` | Nonnegative count to exclude at the beginning and positive measured count set **before** capture. |
| `visual` | `"pass"`, `"fail"`, `"uncertain"` or null (not reviewed). Never infer pass from timing. |
| `origin_ns`, `frames` | Timestamp at the presentation just before the first interval, followed by exactly warmup + expected interval records. |

### Per-frame object

* Required: `index` (consecutive from 0, including warmup) and `present_ns`
  (strictly increasing presentation timestamp on one monotonic clock). Subtract
  as integers before converting to ms. Keep the same presentation boundary
  across trials, and use original sequence numbers relative to the first event.
* Optional, omitted or null if unavailable: `cpu_submit_ns` (CPU submission
  duration), `gpu_critical_ns` (independently established causal GPU duration,
  with dependency/fence evidence), `vram_bytes` (sampled resident bytes), and
  `gpu_intervals_ns` (list of [queue label, start, end] spans on **one calibrated
  GPU clock**, end exclusive and greater than start). All counts and ns/byte
  quantities are unsigned 64-bit integers. A known empty interval list is idle;
  an uncalibrated, unaligned or partial queue capture is null, not empty.
* Attribute GPU events to the right frame before reducing. Do not compare GPU
  and CPU clock values directly. Do not assume a busy interval implies a frame
  dependency. For example, [0, 8) and [5, 10) cover 10 units, not 13. A
  critical path cannot be reconstructed from those ranges alone.

## Output and decision rule

`rows` repeats the metadata without raw samples, plus `frame_count`,
`median_frame_ms` (middle pair averaged for even counts), and nearest-rank
`p95_frame_ms` and `p99_frame_ms` (1-based ceil(p × n), no interpolation).
The optional `cpu_submit_ms`, `gpu_critical_path_ms` and `gpu_busy_union_ms`
are separate medians. The latter merges overlapping spans per frame, excluding
gaps. `peak_vram_bytes` is the maximum sampled value, not necessarily the
instantaneous peak. Each optional metric is null unless coverage is complete;
`coverage` reports its measured-frame count keyed by input field.

With `--blocks`, each four consecutive rows must match conditions, warmup,
count, tools and cap. A and B are (build, commit, toggles). The two outer A
identities and the two inner B identities must match in pairs. Equal A/B
identities yield a control. `first_row` indexes the first row starting at zero;
`visual_pass` requires four explicit passes. Each `*_delta` in milliseconds is
the mean of (B₁ − A₁) and (B₂ − A₂); negative means shorter. Deltas are
descriptive, **not** estimates of significance or a keep decision. Compare only
matched blocks, with controls for the same scene and conditions. Recheck a
result within A-A noise or with too few frames for stable tail percentiles.
See [local validation](local-validation.md).
