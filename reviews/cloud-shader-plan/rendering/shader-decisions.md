# Evaluate shadow and reflection evidence offline

Run these commands from this directory with Python 3.10+ and no dependencies:

```sh
python3 -I -B shader_decisions.py --rules
python3 -I -B shader_decisions.py synthetic-evidence.json
python3 -I -B shader_decisions.py - < synthetic-evidence.json
python3 -I -B test_shader_decisions.py
```

The six synthetic examples return three **review** and three **original**
decisions. For example, `ssr.late-wet-road` keeps the original rendering because
color is missing, confidence is unknown, availability before the decision is
false, and the surface is a wet road. Its reasons are:

```json
[
  {"field": "color", "reason": "missing"},
  {"field": "confidence", "reason": "unknown"},
  {"field": "available_before_decision", "reason": "required_false"},
  {"field": "wet_road", "reason": "blocker_present"}
]
```

**Review is only a label for manual inspection.** No code runs in the renderer
or changes a dispatch, setting, RT flag, history write, or GI bit. The tool checks
assertions, not their provenance. A fabricated all-safe fixture is not evidence
about the actual game. Do not fill missing data from the rule list.

## Evidence format

Supply a single UTF-8 JSON object with exactly `version` (integer 1) and `cases`
(an array of 1–512 rows). Each row accepts only `id`, `family` and `facts`.
Use unique case IDs; fact keys and IDs start with an ASCII letter or digit and
contain at most 64 letters, digits, dots, underscores or hyphens. See
[the complete examples](synthetic-evidence.json). No game assets, logs, memory
addresses or live process are needed. Only the named regular file or explicit
standard input is read; stdout is the sole result destination.

* `sun`: require proven far/static coverage, a matching cascade, bias, space,
  bounds, depth, age, filter and valid visibility before use. Keep near,
  animated or changing surfaces.
* `local`: require visibility of all occluders, coverage and matching atlas,
  twin and history semantics before the decision. Keep headlights and
  off-screen or moving casters.
* `ssr`: require a stable, rough opaque same-surface hit, usable color,
  confidence, history, timing and wave-safe behavior. `reprojection_or_current`
  means a verified current sample or validated reprojection. Never infer these
  from the mere presence of a pre-pass. Preserve mirrors, glass, paint, wet
  roads, water and holes.

All families preserve moving surfaces, edges, disocclusions, new surfaces,
transitions and camera cuts. `--rules` lists every exact boolean gate. Missing,
null, wrong-type, contrary and unexpected facts all force **original**, each
with its own reason. A missing/unknown family or missing/non-object fact set
also returns **original**. A boolean is never inferred from numbers or strings.

A completed batch exits 0 with `dry_run: true` and input-ordered results, not
permission to optimize. Malformed envelopes, bad IDs, extra row keys, duplicate
JSON keys, invalid UTF-8, non-JSON constants, or limits over 1 MiB, depth 16 or
64 facts per case cause exit 2 and **no partial results**. Keep the original
path on any error. No timing, speedup, or hardware claim follows from counts.

## Coverage

The tests cover every boolean assignment separately for each family's required
and blocker groups with the other group fixed safe, every cross-group pair
of failed/unknown gates, all tri-state combinations of selected six-, seven-
and eight-field projections, all individual invalid fields, input bounds,
CLI parity and no partial output on malformed input. They compare the gates to
the pinned audit in `check_shader_contracts.py` when present. This is not an
exhaustive state-space test of the renderer or of all combined gates at once.
