"""Fail-closed offline screening of static bindings and native-half candidates."""
import argparse
import json
from pathlib import Path
import sys

BINDING_PROOFS = ("static_index", "immutable", "lifetime_proven",
                  "invalidation_proven", "layout_compatible", "replacement_compatible",
                  "all_accesses_proven", "alias_free")
HALF_PROOFS = ("device_native16", "shader_model_supported", "dxil_valid",
               "half_inputs", "half_output", "denormals_preserved", "signed_zero_exact",
               "nan_inf_exact", "conversion_exact", "contraction_disabled",
               "unmodified_scalar", "precision_proven")


def uint(n):
    return type(n) is int and 0 <= n < (1 << 64)


def validate_keys(row, keys, where):
    if not isinstance(row, dict):
        raise ValueError(f"{where}: object required")
    unknown = set(row) - set(keys)
    if unknown:
        raise ValueError(f"{where}: unexpected fields {sorted(unknown)}")


def rows(value, where):
    if not isinstance(value, list):
        raise ValueError(f"{where}: array required")
    seen = set()
    for row in value:
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or not key.strip() or key in seen:
            raise ValueError(f"{where}: unique nonblank string id required")
        seen.add(key)
        yield row


def binding(row):
    name = row["id"]
    validate_keys(row, (*BINDING_PROOFS, "id", "kind", "host_va", "view_bytes",
                        "last_byte_exclusive", "gpu_written"), name)
    issues = [k for k in BINDING_PROOFS if row.get(k) is not True]
    if row.get("gpu_written") is not False:
        issues.append("gpu_written")
    kind = row.get("kind")
    if kind not in ("raw_srv", "cbv"):
        issues.append("kind")
    address, size, end = (row.get(k) for k in ("host_va", "view_bytes", "last_byte_exclusive"))
    if not uint(address) or not address or address % (256 if kind == "cbv" else 16):
        issues.append("host_alignment")
    if not all(map(uint, (address, size, end))) or not (
            0 < end <= size <= 2**64 - address and (kind != "cbv" or size <= 65536)):
        issues.append("range")
    return {"id": name, "blockers": issues}


def signature(row):
    name = row["id"]
    validate_keys(row, ("id", "constant_dwords", "root_descriptors", "tables", "candidates"), name)
    counts = [row.get(k) for k in ("constant_dwords", "root_descriptors", "tables")]
    used = counts[0] + 2 * counts[1] + counts[2] if all(map(uint, counts)) else None
    items = [binding(v) for v in rows(row.get("candidates"), name)]
    # Preserve tables. Treat the complete set of otherwise-safe candidates as
    # simultaneous. Never silently choose a priority order under budget pressure.
    wanted = sum(not x["blockers"] for x in items)
    new_cost = None if used is None else used + 2 * wanted
    for item in items:
        if new_cost is None or new_cost > 64:
            item["blockers"].append("signature_budget")
        item["decision"] = "descriptor" if item["blockers"] else "review_only"
    return {"id": name, "current_dwords": used, "proposed_dwords": new_cost, "candidates": items}


def half(row):
    validate_keys(row, (*HALF_PROOFS, "id", "operation", "rounding"), row["id"])
    issues = [k for k in HALF_PROOFS if row.get(k) is not True]
    if row.get("operation") not in ("v_add_f16", "v_sub_f16", "v_mul_f16"):
        issues.append("operation")
    if row.get("rounding") != "nearest_even":
        issues.append("rounding")
    return {"id": row["id"], "blockers": issues, "decision": "keep_f32" if issues else "review_only"}


def screen(doc):
    validate_keys(doc, ("schema", "signatures", "half_sites"), "input")
    if doc.get("schema") != "vodka.eligibility.v1":
        raise ValueError("expected schema vodka.eligibility.v1")
    signatures = [signature(s) for s in rows(doc.get("signatures", []), "signatures")]
    sites = [half(s) for s in rows(doc.get("half_sites", []), "half_sites")]
    bindings = [c for s in signatures for c in s["candidates"]]
    if not bindings and not sites:
        raise ValueError("at least one site required")
    return {"schema": "vodka.eligibility.report.v1", "signatures": signatures, "half_sites": sites,
            "totals": {"bindings": len(bindings), "half_sites": len(sites),
                       "review_only": sum(s["decision"] == "review_only" for s in bindings + sites)}}


def unique_fields(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate field {key}")
        obj[key] = value
    return obj


def invalid_number(value):
    raise ValueError(f"invalid JSON number {value}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="JSON file, or - for stdin")
    args = parser.parse_args()
    try:
        raw = sys.stdin.read() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
        doc = json.loads(raw, object_pairs_hook=unique_fields, parse_constant=invalid_number)
        print(json.dumps(screen(doc), sort_keys=True, indent=2, allow_nan=False))
    except (OSError, ValueError, RecursionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
