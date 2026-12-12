# Offline acceptance runner

Use a disposable, network-denied workspace with no credentials or personal drives. Prepare three separate directories: the unmodified extracted ZIP kit, a clean checkout of the baseline at `b41937665944205050d39aca516887a53b2796c9`, and a clean candidate checkout of this branch containing that Git history. Use Python 3.10+ and installed Git. Run from the candidate root:

```sh
python3 -I -B scripts/cloud_perf/accept.py --baseline ../custom-vodka --kit ../custom-vodka-cloud-plan --output ../checks-01
```

The output must be a new directory outside both trees and the kit. Use a new name for each run. The runner checks the SHA-256 of the original ZIP's Python script and manifest before invoking either preflight. It separately checks baseline HEAD and clean status, both kit commands, candidate cleanliness and ancestry, then exercises portable test suites. Optional draft, repeated-block, and DXC comparison tests run when present. The unverified arithmetic draft is not applied. For the harness boundary tests run `python3 -I -B scripts/cloud_perf/test_accept.py`.

Exit 0 means requested checks passed, **not** that native validation occurred. Exit 1 means a gate failed; exit 2 indicates invalid invocation or unsafe output. See `results.json` and individual text logs in the output directory. Local logs include paths; do not publish them. Source-linked failures stop subsequent checks. On Linux the native statuses remain “not run”. No timing measurement, game data or packaging is involved.

## Optional Windows lane

Only in an isolated x64 MSVC developer shell after reviewing build scripts, with Windows SDK, x64 DXC, pinned Rust 1.98.1 binaries directly on PATH (not rustup proxies), and a disposable complete Cargo cache already staged, append `--native-cache C:/isolated/cargo-home`. Use a worker-level network block and keep credentials away; this script **does not create a sandbox**. It sets Cargo offline, separates baseline and candidate targets, checks local dependency metadata and invokes the shader library suite plus `scripts/check.ps1 -Scope Runtime` per checkout. The first failed checkout stops the native lane. It then checks the candidate in unset → enabled → unset processes, the ignored SDK validator and the ignored two-cache fixture. Nothing starts the game, installs a toolchain or changes the live installation. Full baseline-vs-candidate native disassembly, cold/warm cache reloads, DXC reflection comparison and actual hardware remain separate gates; see [fault notes](fault/fault-offset.md).
