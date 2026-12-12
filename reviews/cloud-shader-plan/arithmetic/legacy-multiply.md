# Legacy multiply: reject the shader-wide mask exemption

**Disposition:** no source change. A class mask describes what one compare observes, not what every consumer of a product observes. A positive counterexample needs no infinities in the multiply itself.

## Counterexample and bit oracle

Take a synthetic shader with one constant-mask `v_cmp_class_f32(..., 0x204)` and two **distinct** multiply sources: `+0` and `−2`. Give the compare an independent infinity input (also keeps an EXEC-updating comparison live). Observe the product as an integer. The pinned non-fast lowering computes the product, then selects literal positive zero if either source compares equal to zero. A bare multiply preserves the XOR of zero signs. The following are model observations, not measured hardware results:

| Input / observer | Guarded | Bare |
|---|---:|---:|
| +0 × −2, reinterpreted | 0x00000000 | 0x80000000 |
| −0 × +2, reinterpreted | 0x00000000 | 0x80000000 |
| Reciprocal of first result, IEEE model | 0x7f800000 | 0xff800000 |
| ±∞ or NaN × ±0 | 0x00000000 | NaN (payload unspecified) |
| Smallest positive subnormal × −2, signed flush on compare and multiply | 0x00000000 | 0x80000000 |

Mask 0x204 alone detects neither zero, and treats the reciprocal infinities alike. **The distinguishing observation is the downstream bit use**, not the mask. An unfused add of negative zero can preserve the distinction too. A separate dynamic mask can discriminate ±0; it is not eligible for the hypothesized exemption. With denormals preserved by both operations the last example instead agrees at 0x80000002. The models split compare flushing from arithmetic flushing rather than assuming a device mode.

## What the pinned code actually does

Source at `b41937665944205050d39aca516887a53b2796c9`; references below are relative to `crates/larp-shader/src/emit/`.

- `lower.rs:40–68, 2841–2869`: unguarded path returns the multiply. The NVIDIA host shortcut can skip **one** compare for a known normal constant, keeping the check of its partner. This is not permission to remove the second check.
- `lower.rs:3619–3626, 6172–6191`: f16/f32 CMP_CLASS and CMPX_CLASS block the general fast path shader-wide regardless of mask. Matching source operands with matching modifiers and lane treatment already have a separate square path (`5577–5595`). That case is excluded from the proposal. `mod.rs:240–252` enables FAST_MUL_LEGACY by default. The helper feeds MUL, MAC and MAD (`lower.rs:11279, 11482, 11494`); do not silently contract the last two.
- `lower.rs:112–240, 13180–13216`: class encoding includes sign and NaN classes. 0x204 means both infinities. Class width and EXEC update affect which lanes see a predicate; they do not prove product equivalence.
- `bitcode.rs:499–545`: may_be_non_finite is a bounded warning, not an exhaustive range proof. Explicit non-finite constants and selected producers trigger it; an unknown load or a join beyond the traversal depth can fall through. Even a true finite-only proof would leave the signed-zero counterexample.
- The staged kit describes Vodka #1065 (mask exemption) versus Larp #1511 (interval reasoning). Their referenced commits were absent from the offline checkout. This is a comparison of the stated strategies, **not** a review of their actual diffs.

## Reproduce and interpret

Run `python3 -I -B test_legacy_mul.py` here. Seven tests passed (Python 3.12.16; exit 0). The census is 4 opcodes × 3 mask forms × 8 operand patterns = **96 one-site programs**. A hypothetical constant-0x204 exemption with the modeled depth-3 exclusions opens **28**; **24** have at least one differing input. The other four are normal controls, not a performance or coverage estimate. All 1,024 masks are exercised against each of ten bit classes for f16/f32 and CMP/CMPX, including inactive lanes. The fixtures model both arms of select/phi joins, nested provenance and direct/indirect non-finite inputs. They do not execute shader code or assume those sites survive constant folding. The binary32 oracle multiplies decoded binary32 operands in binary64 and rounds back once; a finite binary32 product needs at most 48 significant bits.

**Future gate:** prove each operand independently finite and non-zero under every reachable compare mode (normal finite on every incoming path is a conservative sufficient condition for avoiding the selects). Keep the same product semantics, modifiers, rounding, fast flags and downstream contraction rules. Unknown sources, mixed paths, unsupported modes or obstructions to bitwise equivalence keep the existing checks. A narrower experiment still requires real emitted/optimized DXIL comparison and separate baseline/candidate Windows tests. No global fast-math change, shader-cache change or FPS claim.
