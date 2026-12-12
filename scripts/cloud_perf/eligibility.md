# Static binding and FP16 evidence screen

From this directory, Python 3.10+ and the standard library are sufficient:

```sh
python3 -I -B eligibility.py eligibility.example.json
python3 -I -B eligibility.py - < eligibility.example.json
python3 -I -B test_eligibility.py
```

The tool reads one offline evidence document, never a live process, and writes the
JSON report to stdout. Exit **0** means the document was screened, not that any
change is safe. Exit **2** denotes invalid input, including duplicate JSON keys,
unknown fields, blank or duplicated row IDs in a list, malformed containers or
non-standard non-finite numeric literals. Missing facts are blockers; missing
lists default to empty at the root. At least one candidate or half site is required.

Use the accompanying synthetic example as a template. Facts must be established
independently from a matching shader, pipeline layout and device. A truth value
must be a JSON boolean, not a string or 0/1. Use null if unknown. Do not include
game data, memory dumps, secrets or real addresses in any published example.

## Input: vodka.eligibility.v1

- `signatures`: one row per independent complete signature. Provide `id`, total
  `constant_dwords`, number of `root_descriptors` and `tables` across all stages,
  counting shared parameters once. Counts are non-negative integers. Each row's
  `candidates` array lists all **new** proposed descriptors together.
- Candidate: `id`, `kind` (`raw_srv` or `cbv`), `host_va` (positive integer
  hypothetical GPU byte address), `view_bytes` and `last_byte_exclusive` (greatest
  accessed offset plus its access width, in bytes from that base). Use an unsigned
  64-bit address, positive extents, no range wrap and no read past the original
  view. Raw SRVs require 16-byte alignment without bias; CBVs require 256-byte
  alignment and at most 65,536 bytes. These are conservative study gates, not
  general API rules.
- Require `static_index`, `immutable`, `lifetime_proven`, `invalidation_proven`,
  `layout_compatible`, `replacement_compatible`, `all_accesses_proven` and
  `alias_free` true, and `gpu_written` false. This covers every possible path,
  alias and lifetime through completion, not just a single frame. Keep all
  existing tables. Charge 2 DWORDs per otherwise eligible candidate on top of
  `constant_dwords + 2 × root_descriptors + tables`. If the result is unknown or
  above 64, none advance. Submit a smaller set explicitly to compare alternatives.
- `half_sites`: per-site `id`, `operation` (`v_add_f16`, `v_sub_f16` or
  `v_mul_f16`), `rounding` (`nearest_even` only). Require positive device and
  shader-model evidence (`device_native16`, `shader_model_supported`), validated
  code (`dxil_valid`), actual half operands and result (`half_inputs`,
  `half_output`), and verified `denormals_preserved`, `signed_zero_exact`,
  `nan_inf_exact`, `conversion_exact`, `contraction_disabled`,
  `unmodified_scalar` and `precision_proven`. Require equivalence to the intended
  source modes including modifier, storage and conversion behavior. No packed,
  fused or mixed-precision operations qualify.

## Output: vodka.eligibility.report.v1

Each site receives a decision and a list of unsatisfied facts. `review_only`
means the **supplied declarations** met the static screen. The other decisions
are `descriptor` and `keep_f32`. No proof is inferred, no flags or shaders are
changed, no candidate is automatically applied and no performance is projected.
The synthetic example returns three review-only rows among five bindings and
three half sites; the two signature proposals cost 64 and 65 DWORDs respectively.
