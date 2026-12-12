# Vodka cloud engineering branch

The upstream base is Vodka v0.6.3, commit `b41937665944205050d39aca516887a53b2796c9`. This branch is for opting in to isolated experiments and reproducing measurements. It is not a release. The prior offline study is preserved in [the review bundle](../../reviews/cloud-shader-plan/REPORT.md). No game data, generated shaders, binaries or build caches are tracked.

## Implemented

* **Shader fault addresses.** The code is live in the source tree but off by default. In an isolated candidate, `LARP_FAULT_OFFSET_GUARD=1` puts the remainder, add and shift in the existing active missing-page branch. Unset it to preserve baseline lowering. Cache identities differ by switch value; source changes can also cause a one-time cache rebuild even while off. The [fault experiment notes](fault/fault-offset.md) describe the native stop gate.
* **Measurement.** The [portable CLI](README.md) imports an explicit present-start CSV dialect, aggregates timestamped frame intervals and compares matched blocks without inventing CPU/GPU telemetry. Its synthetic capture fixture goes through the exact same CLI.
* **Hybrid sun, local and SSR.** The [dry-run classifier](../../reviews/cloud-shader-plan/rendering/shader-decisions.md) is executable, but never changes a shader. It returns the original path for incomplete or unsafe evidence and gives per-field reasons.
* **AMD-to-NVIDIA arithmetic.** The 0x204 relaxation remains rejected. A separately testable [strict multiply draft](draft/strict-mul-select.md) leaves the remaining zero test and multiply result intact, but is deliberately **not applied** pending native validation.
* **Native resource binding and FP16.** The [offline screening tool](eligibility.md) checks evidence, binding budget, precision and conservative fallback. It does not change root signatures or lower half arithmetic on the GPU.

## One-command acceptance

Use [the offline acceptance runner](acceptance.md) with a separate pin checkout, the original ZIP extracted into a sibling directory, and a fresh output directory. It checks both kit preflights, source and fixture tests, and lists what the machine did not run.

## Public shader DXC audit

On a disposable machine with trusted DXC already installed, run from the repo root:

```powershell
python -I -B scripts/cloud_perf/audit_dxc.py --repo . --dxc C:/path/to/dxc.exe > shader-dxc-evidence.json
```

The filename is illustrative; put the report outside the checkout. The audit stages only the 12 pinned public compute sources and their one required include using committed Git blobs. It then runs the exact release compile options and a second compile retaining the reflection listing, both in a temporary directory. Exit 1 indicates a compile or output failure; exit 2 indicates unavailable tools or source. The report provides text and digests, not replacement shaders. The [DXC comparator](compare-dxc.md) checks the retained listings against the pinned register and thread-group inventory. The smoke tests use a fake compiler and synthetic listings; it does not substitute for an actual Windows run or a driver/ABI validation.

## Stop gates for hardware testing

Do not use an existing installation for the build. Offline MSVC, the Windows SDK, the pinned Rust toolchain and the matching Cargo cache must already be staged. Run the pinned baseline and each candidate with separate build directories. First run the compiler unit tests and repository runtime tests with Cargo offline; native DXIL and GPU/driver behavior are not established by the Linux tests. See the [local checklist](local-validation.md) for warmed A–B–B–A blocks and visual scenarios. Promote nothing on the basis of instruction counts alone. Keep the default shadow, GI, and reflection paths; a dry-run eligibility result never authorizes a shader replacement.

## What passed

63 portable implementation tests passed on Linux: 21 measurement, 11 shader decision, 6 fault-placement and cache-input checks, 5 binding/half screening, 11 DXC tool wiring and comparison, 4 strict multiply draft, and 5 acceptance-runner tests. The 12 pinned sources and required include were located; real DXC was not available. Neither FPS nor actual GPU program behavior was tested. The original infinity-class exemption remains rejected because signed zero is observable.
