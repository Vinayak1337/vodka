# Vodka shader review: pinned v0.6.3

> Historical audit for the separate review branch. The engineering branch carries a newer five-file fault experiment and runnable tooling. Start at [the engineering guide](../../scripts/cloud_perf/ENGINEERING.md); do not reapply the older review patch here.

**Decision:** no unproven runtime change. This branch adds review material and offline tests only. It does not apply the draft fault-offset patch or change RT, GI, settings, cache behavior, shader replacements, or workflows.

Baseline: [skuza-oss/vodka v0.6.3](https://github.com/skuza-oss/vodka/tree/b41937665944205050d39aca516887a53b2796c9), exact commit `b41937665944205050d39aca516887a53b2796c9`. The initial clean checkout passed the supplied unchanged manifest preflight: five synthetic tests and metadata/anchor checks across 37 committed files, including 12 compute shaders. A different local runner base is not assumed equivalent.

| Lane | Result | Disposition |
| --- | --- | --- |
| Fault address arithmetic | [Standalone default-off candidate](fault/fault-offset.md) moves address math under the existing active missing-page guard. Synthetic control-flow, offset, and cache-key input checks pass. Generic LLVM 19.1.7 at O2 sinks the original and emits identical optimized proxy IR for both versions. | **Review-only patch, not applied.** No benefit demonstrated. Native emitter tests, native DXIL validation and the actual optimizer comparison were not run. |
| Legacy multiplication | The [proposed infinity-only class-scan exception](arithmetic/legacy-multiply.md) is insufficient: `+0 × -2` can change from `+0` to `-0`, observable by bitcast or reciprocal. | **Rejected.** No compiler change. |
| RT shader contracts | [Mapped 12 pinned shaders](rendering/shader-contracts.md) and offline policies for sun, local-light atlas, and reflections. Matching resource declarations do not prove fallback equivalence. Valid in-time raster visibility and SSR color were not established. | **Analysis only.** No live substitution; preserve original paths and GI. |
| Frame measurements | Added a schema, portable reducer, tests, and a local RTX 3070 validation checklist. Queue overlap is not treated as an estimated GPU critical path. | **Ready for future measurement.** No measured FPS, quality, or GPU timing result. |
| Static bindings and native half | [Conservative eligibility and arithmetic oracles](arithmetic/binding-half.md) only. Runtime layout, device behavior, and measurements are outstanding. | **Deferred.** No root signature or precision change. |

## Reproduce the portable checks

On Linux x86-64 the review used Git 2.56.1, Python 3.12.16 and generic libLLVM 19.1.7. From the repository root, with no game data or toolchain fetch, run the following. The source-linked tests need a distinct exact-baseline worktree because the review branch itself adds this directory.

```sh
git worktree add --detach ../vodka-v063-baseline b41937665944205050d39aca516887a53b2796c9
cd reviews/cloud-shader-plan
base=$(cd ../../../vodka-v063-baseline && pwd)
python3 -I -B fault/test_fault.py --repo "$base"
python3 -I -B fault/llvm_proxy.py                  # requires the installed libLLVM 19 C API
python3 -I -B arithmetic/test_legacy_mul.py -v
python3 -I -B arithmetic/test_followups.py -v
python3 -I -B rendering/check_shader_contracts.py --repo "$base"
python3 -I -B measurement/test_frame_metrics.py -v
git -C "$base" apply --check "$PWD/fault/guard-fault-offset.patch"
git -C "$base" status --short
```

All 40 Python tests passed (five supplied, 35 new). The LLVM proxy and the draft patch apply check also passed. See [test results](test-results.txt), [measurement schema](measurement/frame-schema.md), and the [local validation checklist](measurement/local-validation.md). Keep unavailable measurements null. The isolated cloud image had no Rust/MSVC/DXC lane, and no game, graphics workload, or release build ran. Nothing here estimates a frame-rate gain or substitutes for the native baseline/variant comparison.
