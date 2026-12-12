# Fault-ring address placement — implemented, off by default

**Branch status: implemented; do not enable by default.** The source changes are
already present on this experiment branch. Base: `skuza-oss/vodka@b41937665944205050d39aca516887a53b2796c9`.
No build or installation was made. Generic LLVM already sank the expression in a reduced
control experiment. There is no demonstrated improvement. Only the target
translator and driver can settle whether the proposed placement would survive.

## What the candidate changes

[`guard-fault-offset.patch`](guard-fault-offset.patch) contains the experiment
and three Rust regression tests. Do not reapply it on this branch. Only an exact `LARP_FAULT_OFFSET_GUARD=1` opts
in. Like existing switches, this is read once per process. Start a fresh
process for each setting. The default emits the same constants and arithmetic
in the original order, before creating the fault handle. The opt-in expression
is lazy: on the host it builds the same three instructions once, but in the
true successor. No new GPU branch is introduced.

| Block | Baseline / unset | Opt-in |
|---|---|---|
| Head | Compute clamped page, load directory, test missing and lane, compute fault offset, branch | Same except offset |
| Active missing page | Store page | Compute offset, store page |
| Continuation | Compute host slot/handle and byte | Unchanged |

At the pin, see `crates/larp-shader/src/emit/lower.rs:5072–5140,7108–7135`:
`begin_guarded(Some(missing))` terminates the old block, selects a fresh
true block and keeps the false edge to the join. The page definition dominates
the branch and both successors. On the true edge, remainder → add → shift
precedes the sole consuming store. Neither the join nor the false edge uses
the offset, so no phi is needed. The root UAV handle is still prepared at
entry (`emit/shader.rs:673`). No change to the null view, store arguments,
raw-access bounds clamp, lane predicate, memory loads or continuation.

For the pinned 4,096 dwords (`emit/shader.rs:220`), unsigned remainder by
4,095 is in [0, 4,094]. Adding one and shifting left by two gives an aligned
byte address in [4, 16,380] with no wrap, never dword zero. Disabled or
present lanes do not store. The set of colliding lane requests is unchanged;
this is **not** a guarantee of the winning value in a write race.

## Results and limits

* Linux x86-64, Python 3.12.16, Git 2.56.1. The isolated copy was clean and
  `python3 -I -B cloud_checks.py --repo ../fault-work` from the supplied kit
  exited 0: five kit tests, 37 unique blobs checked. The baseline was not edited.
* From this report's directory, set `REPO` to the isolated experiment checkout containing the pinned
  history and the five matching source files. `python3 -I -B test_fault.py --repo "$REPO"` exited 0 (six tests).
  It reads committed blobs, applies and reverses the patch only in a temporary
  directory, compares all five patched and restored files byte for byte, checks guard,
  store and continuation source invariants, and replays the extracted integer
  operations. 1,031 pages × three copy values × three lane states = 9,279
  cases per placement, plus 32- and 64-lane collision fixtures. These are
  synthetic lane traces, not shader execution. `git apply --check` against
  the clean pin, `git apply --check --reverse` against the experiment, and
  `git diff --check` all exited 0.
* Cache audit: `larp-shader/src/lib.rs::sources()` covers the three changed
  shader files. The other two changes are tests in the GPU crate. Adding the switch once to `SWITCHES` reaches both
  `larp-gpu/src/shader_cache.rs:197` (name, equals, value, NUL) and
  `larp-gpu/src/pipeline/manifest.rs:543` (lengths and presence tag).
  The portable test compares these **serialized contributions** in six
  separate processes, including unset → 1 → unset; the final unset returns
  to the first, and 1 differs in both streams. It does not execute the real
  BLAKE3 or disk-cache code. Explicit 0 is also disabled but can get a
  different key from unset. Changed sources invalidate old entries even with
  the switch off; do not expect baseline and patched caches to match.
* `python3 -I -B llvm_proxy.py` exited 0 using system LLVM 19.1.7.
  [Pre/post IR](llvm-proxy.txt) shows both fixtures passed LLVM verification
  before and after `default<O2>`. Both optimized outputs are identical:
  LLVM moved the early remainder to the true block and rewrote the offset
  as `(remainder << 2) + 4`. The proxy is a pure unsigned IR diamond and
  opaque note call, **not** DXIL, not DXC, not NVIDIA machine code. The
  translator instead invokes its own `Module::optimise` in
  `emit/shader.rs:869`. In `emit/bitcode/opt.rs` the power-of-two remainder
  rule (~2340) does not match 4,095; simple-diamond folding (~4597) requires
  pure arms and excludes remainder; loop-invariant hoisting (~5965)
  restricts non-header remainder. This static review cannot prove placement
  after every pass or driver optimization.

## Stop gates on an isolated Windows worker

Rust/Cargo, Windows SDK, MSVC, PowerShell and DXC were unavailable here.
No Rust tests or actual DXIL validation were run. Use a separate disposable
copy of the pin, offline lockfile cache and a fresh target directory per build.
Run baseline and candidate through the plan's Windows commands. Use the implemented branch as the candidate, or apply the
standalone patch **once** to the clean pin. On the candidate, run:

```powershell
$ErrorActionPreference = 'Stop'
$env:CARGO_NET_OFFLINE = 'true'
foreach ($value in @($null, '1', $null)) {
    $env:LARP_FAULT_OFFSET_GUARD = $value
    cargo test --locked --offline --lib -p larp-shader fault_offset_placement_before_and_after_cleanup
    if ($LASTEXITCODE) { throw 'IR check failed; stop and inspect the optimizer' }
}
cargo test --locked --offline --lib -p larp-shader fault_offset_validates_both_containers -- --ignored
if ($LASTEXITCODE) { throw 'DXIL validation failed' }
cargo test --locked --offline --lib -p larp-gpu fault_offset_cache_keys -- --ignored
if ($LASTEXITCODE) { throw 'Cache separation failed' }
```

The first fixture drives the production memory emitter using a synthetic
compute shell and dynamic dispatch coordinates, with and without a lane
predicate. It checks definition dominance, offset-chain placement and the
guarded store before and after the translator's own passes, and compares
environment-selected container bytes to explicit selection. The second
invokes the SDK validator on all four combinations. The third starts
isolated processes, probes host view limits and checks that both real
shader-cache build and warm-manifest translation keys change and return.
This is not an end-to-end disk-cache hit test. Compare full translator output from
identical synthetic memory access programs with the unmodified pin and
patched unset → 1 → unset in distinct processes, including the real shader
and warm-manifest identities and a cache reload. Verify baseline-equivalent
off output, dominance and actual optimized disassembly. Reject on mismatch,
if the existing compiler already sinks the work, or if the candidate is
hoisted back. Only proceed to separate hardware timing if a difference
survives and full runtime checks pass. Unset the variable and start a fresh
process to disable; `git apply --reverse <patch>` restores the pristine source.
