# Follow-up feasibility: screening only

**Disposition:** defer both runtime changes. No new translation flag, resource promotion or arithmetic substitution. Evidence is from the pinned source and synthetic screens, not runtime captures. Optional PRs were not staged; comparisons below concern the ideas named in the kit rather than their implementations.

## 1. Static table binding (first to study)

The shader host already supports root CBVs and SRVs. See `crates/larp-gpu/src/pipeline/host.rs:551–552, 866–885, 912–1011`: user-data constants, shared system SRVs and one-view tables are different costs. Do not count descriptor slots as root DWORDs, double-count shared system parameters, or blindly convert SLOT_TABLES. `shader_replace.rs:609–611` checks compatibility; `shader_cache.rs:547, 637–638` serializes separate slot lists. Any actual layout change must revisit replacement ABI, cache invalidation, translation, binding and rollback together.

| Candidate | Evidence and conservative screen | What is missing |
|---|---|---|
| Static raw SRV (idea #3458) | `draw.rs:4348–4371`: no view bound on a root descriptor; the bias convention can shift an address. Require a known 16-byte-aligned host VA without bias, a compatible raw layout and a proof every read fits the original view. | Exact offsets, access widths, aliasing, residency and invalidation. No textures, live indices, GPU writes or unbounded reads. |
| Static CBV (idea #6317) | `draw.rs:2477–2509, 4198–4209`: 256-byte host alignment, real accessible extent up to 64 KiB. Existing paths can copy to scratch. | Demonstrate size, fixed binding and host-copy lifetime; copies could offset savings. A combined root-signature redesign is a different experiment. |

The offline `screen(Read)` in `test_followups.py` consumes facts, not real bindings. It treats uncertain evidence as a veto; every passing case remains **review only**. For the entire signature budget constants at N DWORDs, descriptor tables at one each and root descriptors at two each. Charge two additional DWORDs while retaining the old table, with a hard 64-DWORD ceiling. The synthetic 62+2 case passes, 63+2 fails. Two of eight examples reach review. This proves no actual promotion. Include all stages and simultaneous promotions when calculating the budget, and retain the descriptor path. Later separate CPU setup changes from GPU critical-path cost.

## 2. True half arithmetic (second, higher numerical risk)

`crates/larp-shader/src/emit/lower.rs:12249–12267, 12394–12427` expands half inputs to f32, does arithmetic and modifiers, then narrows. `lower.rs:5674–5716` and `f16native.rs:1–20` describe conversion, including a FAST_FP conversion shortcut and a separate mode-aware path. Native narrowing is not native computation. The #3600 idea requires explicit support for true 16-bit arithmetic, validated DXIL/device capability, consistent precision flags, identical conversion and signed-zero/NaN handling, supported rounding/denormal modes and no unintended fusion. Keep original behavior for unknown or mixed modes, modifiers, packed writes, unsupported hardware or strict outputs without proof.

The separate Python rational reference and host pack/unpack model test:

- All 65,536 binary16 patterns: finite round trips and non-finite class checks only (no NaN payload guarantee).
- 20 × 20 × 3 = 1,200 finite add/subtract/multiply fixtures: exact rational rounding versus widen → round to f32 → narrow to nearest-even; zero sign checked separately. Not exhaustive arithmetic or a native-device test.
- A midpoint, 1 + 3/2048: nearest-even yields 0x3c02, toward-zero yields 0x3c01. Smallest subnormal times one survives in the reference and would disappear under flush-to-zero. Negative zero, overflow and normal/subnormal transitions are tested.
- For half patterns 0x3c01 and 0x3bfe, rounding the product before subtracting one gives 0x0000; contracting yields 0x8010. Do not fuse across a required narrow.

Run `python3 -I -B test_followups.py` here: five tests passed (Python 3.12.16, exit 0). Tests are screens, **not** permission to enable either experiment. Do not combine the two. Defer additional recording threads, wave and mesh work until device traces establish a bottleneck.
