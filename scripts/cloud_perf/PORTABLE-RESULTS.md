# Portable acceptance results

Platform: Linux x86-64, Python 3.12.16, Git 2.56.1. Clean pinned baseline and clean disposable candidate verified separately. See [acceptance.md](acceptance.md) for the one-command entry point and exact inputs.

| Check | Passing tests | Exit |
| --- | ---: | ---: |
| Original ZIP kit tests, rerun with the exact source pin (37 checked files) | 5 | 0 |
| Fault-offset models, cache-input separation and byte-for-byte source checks | 6 | 0 |
| Pinned rendering contracts and protected-surface policy | 7 | 0 |
| Shader decisions CLI | 11 | 0 |
| Rejected legacy multiply cases and binding/half oracle | 12 | 0 |
| Frame metrics, capture import and repeated A/B blocks | 21 | 0 |
| Binding/half screening CLI | 5 | 0 |
| DXC audit wiring and listing comparison on synthetic fixtures | 11 | 0 |
| Standalone arithmetic draft | 4 | 0 |
| Acceptance-runner boundary tests | 5 | 0 |
| **Distinct checks** | **87** | **0** |

The two kit invocations run the same five test cases; they are counted once. No Windows/Rust/MSVC run, real DXC/DXIL audit, live GPU timing, or game run was performed. These results are not a release qualification.
