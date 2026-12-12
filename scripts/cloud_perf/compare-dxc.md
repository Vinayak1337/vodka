# DXC reflection check

This companion to `audit_dxc.py` uses only Python's standard library. Pass the JSON audit report from a trusted, prestaged DXC run. Keep scratch files and reports outside the checkout and every runtime replacement directory.

```sh
python3 -I -B compare_dxc.py /path/to/shader-dxc-evidence.json
python3 -I -B test_compare_dxc.py -v
```

Exit **0** requires matching listing columns for all twelve shader IDs. Exit **1** means review the emitted JSON. Exit **2** means the input could not be read or was invalid, such as a duplicate shader ID, incorrect pin or compile flags. The comparator checks the two variants for successful reported compilation, then parses only the reflection companion's text. It does not validate either binary.

* **match**: NumThreads and the reflected set of single-element register/space slots match the pinned lexical inventory. DXC's `cb` register spelling maps to `b`; omitted space means space zero. The ID column is not a binding.
* **drift**: unexpected register/space or different thread-group dimensions. A move can produce both an extra slot and a missing declaration.
* **possible_elision**: one or more declared bindings were not reflected but there is no other mismatch. An unused declaration may have been removed by optimization; inspect it rather than assuming that this happened.
* **unknown**: missing compiler evidence, source digest mismatch, unsupported binding range, unparsed table, or ambiguous rows. Do not allow replacement on this result.

The expected values were taken from the unchanged ZIP manifest (SHA-256 `b03d4d568f3dffdd6744ff278bf0a734c02708524589b78cbba6a29e1263e2f0`) and committed HLSL blobs at `b41937665944205050d39aca516887a53b2796c9`. The five shader entries including `trace_shadow_rays.hlsli` also expect the shared `t253,space1` slot. The emitted audit source digest covers only each primary HLSL file, not the shared include. The Git preflight covers the include separately.

The eight portable tests use **synthetic** DXC-style tables, not real compiler output. DXC, Windows and hardware checks were unavailable in this cloud run. A match cannot prove heap semantics, view mapping, producer ordering, output or temporal equivalence, validated DXIL, runtime ABI or performance.
