# Independent strict-multiply experiment: narrow one zero test

**Status: draft only; not enabled, not compiled here.** Use this standalone diff
against `b41937665944205050d39aca516887a53b2796c9` only in a disposable checkout.
No incidence, native-code reduction or performance improvement is established.

## Why this case

The direct constant test already exists in `emit/lower.rs:40–68` and the generic
comparison of two constants folds in `emit/bitcode/opt.rs:2523`. Instead, the
draft matches this **remaining** shape just before final dead-code elimination,
after the existing algebraic and FMad passes:

```text
scale = select (icmp group_local_id, literal_i32), normal_f32_A, normal_f32_B
p     = strict_fmul scale, other
r     = select (or (oeq scale, +0), (oeq other, +0)), +0, p
     -> select (oeq other, +0), +0, p
```

Either operand and OR order can match. Only the final select's condition
changes. Its new condition is an existing operand of the old OR, so it already
dominates the use. Shared intermediates stay available to other users. No
branch, load, new multiplication or change to class detection or lane masks.
The select stays in place, not a bare multiply. The counterexample to changing
the shader-wide 0x204 rule does not support that wider transformation.

## Local proof and limits

1. Assume a well-formed shader and legal defined DXIL compute/mesh group-local
   IDs. The condition must be a direct integer comparison of
   `flattenedThreadIdInGroup.i32` (opcode 96) or `threadIdInGroup.i32` (95,
   literal axis 0–2) against a literal 32-bit integer. No untrusted condition
   load, unknown call, arithmetic, phi, undef, poison-producing shift or
   arbitrary condition is accepted. This restriction matters: discarding a
   comparison of a poison selection could otherwise hide poison in the final
   select. Invalid shader stages or malformed incoming IR are outside the proof.
2. Both scale arms are literal binary32 normals: exponent 1–254. Neither can
   compare equal to ±0 in preserve or flush modes, regardless of sign.
   Subnormal, zero, infinity or NaN arms do not match. The removed comparison
   is therefore a defined false. OR(false, P) is exactly P, including if P is
   poison. No independent use or recomputation of the other operand is added.
3. The original other-operand comparison, positive-zero bit pattern and exact
   multiply SSA value remain. This preserves which result is selected for
   negative zero, NaN, infinity, denormal and flush cases. No assertion about
   the chosen NaN payload or device flush behavior is necessary. No guarantee
   can be made for undefined behavior elsewhere in the input program.
4. With FAST_FP, skip products outside the existing strict cone (same analysis
   used by the bitcode writer); with FAST_FP off there is no fast multiply
   flag. Removing the redundant check cannot cut off strict floating-point
   predecessors of the selected literal: the selection's only computation is
   the group index comparison, and the product still consumes both operands.
   The pass does not relax flags or introduce contraction. This is an IR
   identity, **not** evidence about the driver, compilation or GPU execution.

## Reproduce

`python3 -I -B test_strict_mul_select.py` beside the diff: 4 tests passed
(Python 3.12.16). The portable predicate model probes both signs and all
exponent fields with four mantissas, both comparison modes and arbitrary
representative product bit patterns. Patch-string checks guard review scope;
they do not compile the Rust. Forward/reverse `git apply --check` at the
appropriate revisions and `git diff --check` exited 0.

For isolated Windows validation, apply only `strict-mul-select.patch`. Run
`cargo test --locked --offline --lib -p larp-shader strict_mul_select` to check
the positive and rejection IR fixtures, then the full baseline and candidate
commands from the plan. No toolchain or dependencies were downloaded here.
The opt-in requires DEAD (pass bit 1) and exactly
`LARP_STRICT_MUL_SELECT=1`, read once per process. With it unset or disabled,
the transform is skipped. `lib.rs::sources()` covers both changed files;
`SWITCHES` feeds shader_cache.rs and pipeline/manifest.rs. Compare separate
unset → 1 → unset processes with isolated shader and warm caches. Validate
actual DXIL and inspect disassembly, strict flags, signed zero and nonfinite
outputs before considering release. Reject if no sites survive or the cost
does not improve beyond measurement noise. To undo, unset and restart; reverse
the standalone patch in the isolated checkout. No other experiment required.
