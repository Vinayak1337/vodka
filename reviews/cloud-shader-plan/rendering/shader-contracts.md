# Shader contracts and hybrid decision gates

**Disposition: retain existing rendering.** All 12 compute sources were reviewed at
`skuza-oss/vodka@b41937665944205050d39aca516887a53b2796c9`. There is evidence of a
raster cascade pass and a local shadow atlas, but not of safe substitution at the
decision points. No dispatch, shader, GI, RT, cache or setting was changed.

## Read-only settings matrix

`crates/larp-game/src/settings.rs` defines the following controls. Q = low / medium /
high / ultra (0–3), S = off / on (0–1), see lines 301–304. “Now” and “Reset” are
source metadata, **not** a claim that a change works. All rows except Ray Reconstruction
are marked `untested`. No current user setting or operating value was read.

| Control | Values / application | Line(s) | Keep or evaluate later |
|---|---|---:|---|
| directional_shadow_quality, local_shadow_quality | Q / Reset | 726, 730 | Keep; no known mapping to individual RT programs |
| global_illumination_quality | Q / Reset | 727 | Preserve GI |
| mirror_quality, reflection_quality | Q / Reset | 731, 733 | Keep; not proof of SSR input |
| bvh_quality | Q / Now | 741 | Keep; affects structure, not fallback visibility |
| directional_screen_space_shadow_quality | F32 0–3 / Now | 746 | No evidence of off-screen coverage |
| rt_directional_shadows | Q / Now | 772 | Isolate one lower level in a later trial; low is not necessarily off |
| rt_local_shadows | Q / Now | 773 | Preserve; atlas layout matters |
| rt_lod_light_shadows | S / Now | 774 | Only in a separate future comparison |
| rt_dynamic_shadows | S / Now | 775 | Keep moving shadows |
| shadow_alpha_shadow_quality, shadow_grass_shadows, shadow_soft_shadows | Q / Now, Now, Reset | 776, 778, 781 | Preserve thin and animated casters |
| shadow_alpha_tinted_shadows, shadow_long_shadows, shadow_particle_shadows | S / Now | 777, 779, 780 | Preserve |
| ssro_sample_count | 1, 2, 4, 8 / Now | 783 | Not proof of a valid same-pixel color |
| water_reflection_ssr | S / Now | 796 | Water only; not an opaque substitute |
| ray_reconstruction | S / Now | 479–487 | Denoiser, not a source of visibility; startup filters matter |

Separately, `crates/larp-gpu/src/rt.rs:200–215` accepts default/hardware or an
empty TLAS (“off”). An empty structure makes rays miss. It cannot provide the
missing shadow visibility or reflection color. Keep hardware RT.

## Inventory and conventions

Line references under each hash refer to `shaders/replace/<hash>.compute.hlsl`.
All entries use `main`, WaveSize 32 and groups X × 1 × 1; **X is not wave size**.
All have **b0 space0** (user data) and **t252 space1** (table lists).
Extra samplers below are space0; extra t-registers are space1. Numeric view entries
mean `index:root.dword` from the adjacent .views; “–” is an absent sidecar on
this pin, not inferred from a null field. L includes `trace_shadow_rays.hlsli`
which adds **t253** for shifted raw accesses; no other include in the 12 files.
The stores column gives representative source lines, not per-frame invocation counts.

| Hash and role | X | Additional registers | Views | Direct traces / included helper calls | Output evidence (lines) |
|---|---:|---|---|---|---|
| 693d1d787d4a22eb sun ¼ | 32 | s0–3 t248 t249 t253 t255 | 0:1.24 1:1.8 | 18 / 0 | S 2238, 8009–9313, 14987–16272, 21748–22992 |
| 7ec122fc9eedf367 sun ⅛ | 32 | s0–3 t248 t249 t253 t255 | 0:1.24 1:1.8 | 18 / 0 | S 2239, 8187–11190, 16908–19896, 25419–28347 |
| 22f3f0f74693bff9 far ¼ | 32 | s0–3 t248 t253 t255 | 0:1.8 | 6 / 0 | S 924, 4965–6208, 10252–11497, 15548–16792 |
| 221925bf9ed4e06e far ⅛ | 32 | s0–3 t248 t253 t255 | 0:1.8 | 6 / 0 | S 926, 4999–7893, 11945–14857, 18932–21876 |
| 96ccb14ef981fd85 local ⅛ | 32 | s0–1 t248 t255 + L | 0:1.24 heap | 0 / 2 | L 113, 4336–4340, 7155–7426 |
| 0e64f14fae060d04 local ¼ | 32 | s0–1 t248 t255 + L | 0:1.24 heap | 0 / 2 | L 121, 4026–4028, 5625–5857 |
| 002e93a6cc2aa355 local ½ | 32 | s0–1 t248 t255 + L | 0:1.24 heap | 0 / 2 | L 111, 3456–3459, 4305–4493 |
| 07c93bfb77fecebb local full | 64 | s0–1 t248 t255 + L | 0:1.24 heap | 0 / 2 | L 109, 3493–3495, 3951–4099 |
| dbdbf36298727135 local adaptive full | 32 | s0–1 t248 t255 + L | 0:1.24 heap | 0 / 4 | L 169, 4281–4285, 8264–8467 |
| b1eb5db361c10621 full filter | 64 | t253 | – | 0 / 0 | F 423, 1477–1561 |
| c07823591d4c66c0 compact filter | 64 | t253 | – | 0 / 0 | F 427, 1481–1565 |
| f0c91b4d2578f5bf material masks | 64 | s0 t253 | – | 0 / 0 | M 271–276, 376, 861–862, 938–1013 |

These are lexical declarations, **not reflected DXIL or a schedule**. t253 is
view byte shift, t255 stride, t248/249 acceleration structures. ResourceDescriptorHeap
slots are indirect, including per-lane nonuniform lookups. T0/T1 below are user-data
table bases (dwords 4/5); +numbers are **decimal descriptor byte offsets** unless
hexadecimal. The list load at `((table + offset) >> 5) << 2` yields a slot or encoded
constant-view word. It does not identify the live resource. Preserve clamps, raw
view shifts, top-bit constant-view handling and original memory writes. Per
`shaders/replace/README.md:16–30, 74–99` the translated interface remains authoritative;
a sidecar may declare structures, not arbitrary new SRVs or a root signature.

### S — temporal sun, four variants

* All four read a tile list through T0+1920, T1+64/128/448 for indexing/bounds and
  buffers, T0+2240 and the T1+352 read/write state for phase selection. Texture
  accesses include T1+192/224/256/288 and T0+800. E.g. 693d:2086–2189, 2320,
  2380, 7649. Raw/typed buffers, alpha textures and candidate data are indexed
  through the heap. Actual frame identity, depth convention and history aliases
  cannot be established from names or offsets.
* Quarter: 2×2 footprint, four-way index (&3), group-dependent y shift.
  Eighth: 2×4 footprint, eight-way index (&7), different y stride. Compare
  693d:2135–2164, 7ec1:2141–2165, 22f3:836–860 and 2219:836–860. Bounds, tile
  flags and zero-depth reselection matter; this is not just a ray-count change.
* Main: 12 textual near/continuation sites on scene0 mask 0xE5, six far on
  scene1 mask 0xA0. Far-only: six 0xA0 sites on scene0. Keep alpha acceptance,
  per-lane far culling, interval checks and capped-loop behavior. **View zero
  points at a different root dword**; no swapping by hash or register similarity.
* T1+384 contains packed per-pixel results (8-bit sqrt component and a capped
  upper field); T1+352 is read, conditionally cleared and written with tile flags
  including bit 1, T1+320 receives an auxiliary vector. Three source paths each
  have four or eight result writes plus two tile writes, with one additional
  clear site (19 vs 31 static texture stores). Preserve coupled outputs. A
  read-before-write and a temporal name do not prove inter-frame ownership.

**Raster lead, not a fallback.** Outside the twelve,
`191ecaed66eea3b1.compute.hlsl:1–9,1835–1837,4463–4465,6529–6530` describes
16×16 tiled cascades, three shadow comparisons against T0+0x360 per path plus
depth marching, and writes T0+0x7e0 (sqrt replicated) and +0x7c0 (four channels).
It also describes a bit-14 tile mark. No evidence connects those outputs to a
sample available before S. Equal tile-list offsets across programs do not prove
aliasing or ordering.

### L and F — local visibility

* L uses the fixed scene if the light record +0x60 low 24 bits are zero, otherwise
  a heap structure with type checks (helper:45–63). Per-lane candidates use
  nonuniform resources, light and material records, palette, depth and textures;
  see 07c9:73–119, 2498–2507, 2924–2940. The helper's one inline query at
  :625 uses accept-first/back-face cull (0x14), mask 0xD5, and a candidate cap;
  it is **not** a non-RT pass. Adaptive has a second owner-aware trace when wave
  results differ (dbdb:1–12, 2714, 3379, 6892, 7039).
* L reads and clears a coarse flag at T1+672 and updates bits including masks
  2, 16 and 1; preserves coarse outputs T1+480/512/544/640, atomic allocation
  and record writes (+384/+448), and matching atlas/twin stores at +576/+608.
  See 07c9:99–109, 3493–3495, 3951–4099. Paired texture store sites in inventory
  order: 4/4/2/1/2 pairs, not effective stores per pixel. Flags and prior atlas
  data cannot be discarded; ping-pong timing/aliasing is unresolved.
* F reads T1+256 records, +32/64/96/160/192/224 cells, +128 atlas if the
  cell index exceeds 255, T0+3520 depth, +4672 normals, constants including
  T0+768/5696 and T1+0/320. T1+288 receives an early or filtered write.
  b1eb reads one record per group, 8×8; c078 two, each 4×8 covering alternate
  columns. Keep width flags and the **group** lane exchange separate from atlas
  addressing. A zero converted cell count stores immediately. For count >10
  and class zero, the special path uses own value plus eight clamped ±2 neighbors
  (one group barrier, 8×8 lane space, not per compact tile). See F:1–51 and final
  stores above. No explicit frame number establishes history ownership.
* `crates/larp-shader/src/emit/by_hash/code.rs:812–912` documents the two additional
  translated writers: eb9a057a81d18c42 full screen-space uses class zero;
  e6ac855a4cddb16d checkerboard chooses its own class-zero value and a copied or
  independently encoded neighbor. Both write +0x140 and +0x160 in **their own**
  T1, not the L offsets. The seven replacements use
  `(floor(63*sqrt(v)+0.5) << 2) | min(class,3)`; the old class-high packing in
  introductory console descriptions is superseded by the host code. Tiled lighting
  (example 1cd9bc634417a981 in that source) can read a byte/255 or two nibbles.
  Byte/255 is within 3/255 of **quantized sqrt visibility**, not necessarily of
  linear v. A fully shadowed class-3 byte is 3, not 192. No live reader list,
  alias, nibble equivalence or off-screen coverage is established by this evidence.

### M — specular and GI classification, not SSR color

T1+0 camera and T0 material/environment (+704/768), depth (+3520), tile skip
(+1664), multiple G-buffer inputs, water masks (+1952/4064) and curve/frame
constants feed M:241–290, 341–446, 830–925. Inactive pixels write class 1,
clear +128/+224 at clamped positions and zero +192. Active pixels write class
at +64; mixed waves must still reduce 2×2 Morton quad bits via lane XOR 1/2
before inactive lanes return. The even lane conditionally writes +32. Keep
lobe selection, planar frustum and stochastic test (:213–227, 887–925).
`rtFlag` controls bent normal handling as well as flag bit 2; +96/+160 store
normal/roughness, +192 carries lobe, secondary lobe, RT or non-RT low bits and
conditional bit 7. No confirmed same-surface SSR color, confidence or valid
prior-frame history is bound here.

## Ordering and stop conditions

Arrows below mean local data dependencies, **?** means an unverified cross-dispatch
edge, not permission to impose an ordering.

```text
cascade comparison → 191eca outputs  ?→  S temporal visibility → tile/pixel state
L trace or translated screen-space → twins  ?→  F atlas filtering  ?→  tiled lighting
G-buffer + water + frame → M material/quad/RT flags  ?→  reflection work selection
Opaque SSR pre-pass → ? hit, color, confidence, metadata  ?→  M or ray consumer
41d9434155880e8a trace → V-buffer (hit IDs, barycentrics) → per-material shading
prior SSR color + depth/motion → ? validated reprojection  ?→  current decision
```

The opaque SSR pre-pass is named at `emit/by_hash/stripped_gone.rs:47` and
`idle_lds_reads.rs:48` under `crates/larp-shader/src`; those lists do not give a
producer barrier or texture identity. `41d9434155880e8a.compute.hlsl:1–5`
documents a hit buffer, not an SSR-color input. A later result cannot gate earlier
work. Keep wave-wide pre-pass participation under review, including mixed glass
and paint; no external PR was applied.

| Candidate | Proven at the decision | Required but not established | Decision |
|---|---|---|---|
| Far static sun | S has its own depth-like inputs and two kinds of RT view | Same-space raster identity, matching depth/bias/cascade/filter, bounds, age, complete coverage and barrier before trace | Keep original, especially near, new or moving geometry, characters, vehicles, wind foliage, cuts and transitions |
| Local light | Atlas byte layout, twin and coarse state writes | Exact producer/consumer order, temporal continuity, coverage including off-screen occluders, identical history and twins | Keep original, particularly headlights and moving casters |
| Rough opaque reflection | Material, stochastic flags, quad and GI side effects | Same-surface hit/color/confidence before decision, current data or valid reprojection, protected materials classified, wave-safe consumers | Keep original for all unknowns, glass, mirror, paint, wet road, water, movement, edges, holes, disocclusion and cuts |

## Reproduction and limits

Run `python3 -I -B check_shader_contracts.py --repo /path/to/pinned-checkout` against
a separate baseline with HEAD at the pin. Six synthetic tests plus one committed
source test passed on Python 3.12.16, exit 0. Without the option the source test
is skipped. These test canonical full/compact footprints, quantized values and
twin order, not the complete decompiled arithmetic, bindings, wave execution or
a hardware dispatch. A review label requires explicit booleans for *all* facts
and is only an offline label. No runtime hook consumes it.

DXC was absent from PATH; DXIL validation/reflection and runtime equivalence are
**pending for all twelve**. On the authorized Windows lane, use
`apps/larp/build.rs:50,102–109` flags `-nologo -T cs_6_6 -E main -HV 2021 -O3
-Qstrip_reflect` and an external scratch output. Also emit a diagnostic reflection
build **without** the strip option; compare reflected bindings, group sizes and
heap flags and check validation. Never place diagnostics in an auto-loaded folder.
Dynamic descriptor identities and GPU ordering still require separate evidence.
