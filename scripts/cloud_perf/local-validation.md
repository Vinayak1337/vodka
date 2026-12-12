# Local validation checklist — not executed here

Use only for a later, separately approved hardware trial. Keep captures,
machine details, saves and raw measurements local and out of Git.

## Before testing

- [ ] Verify the intended local base against public v0.6.3
      `b41937665944205050d39aca516887a53b2796c9`. Do not assume a different
      revision is equivalent. Keep the original installation untouched.
- [ ] Use separate disposable baseline and candidate directories. Review build
      scripts first. On x64 Windows, record Rust 1.98.1 MSVC, compiler, Windows
      SDK, DXC, driver and offline dependency versions. With distinct empty
      target directories and offline mode, run
      `cargo test --locked --offline --lib -p larp-shader` and
      `./scripts/check.ps1 -Scope Runtime` on both. Record each exit status
      and distinguish preexisting failures. Do not compare broken builds.
- [ ] Validate synthetic IR, dominance, DXIL and optimized disassembly. Check
      both shader and warm-pipeline cache separation off → on → off in separate
      processes. Stop if the optimizer already sinks the address work, lifts
      it back out or changes other output. Do not stage rejected experiments.
- [ ] Confirm the active shaders and settings. Keep RT and GI enabled.
      No unproven shadow/reflection fallback. Keep the same preset, route,
      camera, weather, pacing cap, driver, power mode and warm-cache procedure.
      Start native 1920×1080; measure 2560×1440 separately. Verify actual
      internal resolution. Disable frame generation, dynamic scaling and
      upscaling. Do not change simulation timing or enable per-draw baseline
      instrumentation.

## Capture and compare

- [ ] First compare unmodified versus all experiments off. Then change one
      proven experiment at a time. Warm each process separately and preselect
      equal sample counts. For each scene and resolution, take repeated A-A
      controls and at least three warmed A-B-B-A blocks. Preserve run order.
- [ ] Use [the schema](frame-schema.md). Reject incomplete runs. Keep unknown
      fields null. Confirm overlap and causal dependencies before interpreting
      critical-path time. Do not use GPU utilization as pass timing.
- [ ] Inspect matched stills **and** motion: near and distant foliage, traffic,
      moving shadows, wet streets at night, headlights, interiors, glass,
      mirrors, water, new disocclusions and camera cuts. Fail on flicker, light
      leaks, contact loss, missing offscreen reflections or GI shifts.
- [ ] Compare median and P95/P99 paired frame times against repeated A-A noise.
      Inspect VRAM, CPU submit and GPU critical path separately. Reject worse
      pacing, ambiguous visual results or changes no larger than noise.
      Include classification, filtering and synchronization in any later
      hybrid estimate. Revert failed switches and revalidate the restored
      baseline before trying another change. Measure any successful combination
      directly; never sum individual deltas or infer speed from instruction
      counts.
