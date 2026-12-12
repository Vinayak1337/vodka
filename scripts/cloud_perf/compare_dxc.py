"""Read-only comparison of audit_dxc.py reflection listings with the pinned source inventory."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

PIN = "b41937665944205050d39aca516887a53b2796c9"
FLAGS = ["-nologo", "-T", "cs_6_6", "-E", "main", "-HV", "2021", "-O3"]
# Derived from the unchanged kit. Registers include the one shared header where used.
EXPECTED = {
    "693d1d787d4a22eb": ("36e4c347f7c6887724c94168efbf7c17e19cd5e31d75801b347521230dd36b8f",
                         [32, 1, 1], "b0,space0 s0,space0 s1,space0 s2,space0 s3,space0 t248,space1 t249,space1 t252,space1 t253,space1 t255,space1"),
    "7ec122fc9eedf367": ("6e688f57c889d01b2dbe4bd12f92ba5a699e076993edba1669a73b9437df4c24",
                         [32, 1, 1], "b0,space0 s0,space0 s1,space0 s2,space0 s3,space0 t248,space1 t249,space1 t252,space1 t253,space1 t255,space1"),
    "22f3f0f74693bff9": ("eda78ec07ae88cfca2825ffa881c41a4bd1e4edfbc182341becaf038ed3aa30a",
                         [32, 1, 1], "b0,space0 s0,space0 s1,space0 s2,space0 s3,space0 t248,space1 t252,space1 t253,space1 t255,space1"),
    "221925bf9ed4e06e": ("4f2f1f3de6d1e2bf1a9b5c22735db160117eac4dbd8c5a9450c9d88bd4b99fa5",
                         [32, 1, 1], "b0,space0 s0,space0 s1,space0 s2,space0 s3,space0 t248,space1 t252,space1 t253,space1 t255,space1"),
    "96ccb14ef981fd85": ("98d2cc91054c0979ba9b014aefb02631120feb1095691d36b4af39ee61b8d475",
                         [32, 1, 1], "b0,space0 s0,space0 s1,space0 t248,space1 t252,space1 t253,space1 t255,space1"),
    "0e64f14fae060d04": ("955e94f6b388d0da0467bb78a86660dfafba256caeb49209d0f7c52b0c53a360",
                         [32, 1, 1], "b0,space0 s0,space0 s1,space0 t248,space1 t252,space1 t253,space1 t255,space1"),
    "002e93a6cc2aa355": ("38b387c923dfaac05d915cf60e8ed8e46c1eb9da7222155afcde78d475ccb4d0",
                         [32, 1, 1], "b0,space0 s0,space0 s1,space0 t248,space1 t252,space1 t253,space1 t255,space1"),
    "07c93bfb77fecebb": ("ea07ba897d9221e82f955939da33677813931214a36750a5f584ad2ba8e731c0",
                         [64, 1, 1], "b0,space0 s0,space0 s1,space0 t248,space1 t252,space1 t253,space1 t255,space1"),
    "dbdbf36298727135": ("fdd5e7f87f0cc17d37f3a2806f8ced27067d44f2aa253563392ccc8424fd20a2",
                         [32, 1, 1], "b0,space0 s0,space0 s1,space0 t248,space1 t252,space1 t253,space1 t255,space1"),
    "b1eb5db361c10621": ("5a01538c82737f7e4ec4cb949a389fdcbd86572478bc0db06a046d434cdb40f9",
                         [64, 1, 1], "b0,space0 t252,space1 t253,space1"),
    "c07823591d4c66c0": ("efb998621953d52449f28186d114f55073324eb810d9ca2411af322bbf979506",
                         [64, 1, 1], "b0,space0 t252,space1 t253,space1"),
    "f0c91b4d2578f5bf": ("1990f5a7aca947af45a356bdb61eebbe7df25e8c25b116d86c856a466380134b",
                         [64, 1, 1], "b0,space0 s0,space0 t252,space1 t253,space1"),
}
THREADS = re.compile(r"^;\s*NumThreads\s*=\s*\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)\s*$", re.I)
# Match the final two columns, not the internal resource ordinal in the ID column.
BIND = re.compile(r"\s(cb|[btsu])(\d+)(?:\s*,\s*space(\d+))?\s+(\d+|unbounded)\s*$", re.I)


def parse_listing(text):
    if not isinstance(text, str):
        raise ValueError("missing listing")
    lines = [line.strip() for line in text.splitlines()]
    groups = [m.groups() for line in lines if (m := THREADS.fullmatch(line))]
    starts = [i for i, line in enumerate(lines) if re.fullmatch(r";\s*Resource Bindings:", line, re.I)]
    if len(groups) != 1 or len(starts) != 1:
        raise ValueError("missing or ambiguous NumThreads/resource table")
    rows = iter(lines[starts[0]+1:])
    header = next((line for line in rows if line not in (";", "")), "")
    if not re.search(r"\bHLSL\s+Bind\s+Count\s*$", header, re.I):
        raise ValueError("unsupported binding table header")
    if not re.fullmatch(r";[\s-]*-{3,}[\s-]*", next(rows, "")):
        raise ValueError("missing binding table separator")
    regs = set()
    for line in rows:
        if line in (";", ""):
            break
        match = BIND.search(line)
        if not line.startswith(";") or not match or match[4] != "1":
            raise ValueError("unsupported row or array binding")
        kind = match[1].lower().replace("cb", "b")
        name = f"{kind}{int(match[2])},space{int(match[3] or 0)}"
        if name in regs:
            raise ValueError("duplicate binding")
        regs.add(name)
    else:
        raise ValueError("unterminated binding table")
    if not regs:
        raise ValueError("empty binding table")
    return list(map(int, groups[0])), regs


def compare_row(h, row):
    digest, group, decl = EXPECTED[h]
    out = {"shader": h, "status": "unknown", "expected_group": group,
           "expected_registers": decl.split()}
    if row is None:
        return dict(out, reason="missing shader record")
    if row.get("source_sha256") != digest:
        return dict(out, reason="source digest differs or is absent")
    variants = row.get("variants")
    if not isinstance(variants, dict):
        return dict(out, reason="missing variants")
    for name in ("release", "reflection"):
        variant = variants.get(name)
        if (not isinstance(variant, dict) or variant.get("status") != "compiled"
                or type(variant.get("exit")) is not int or variant["exit"] != 0):
            return dict(out, reason=f"{name} failed or missing")
    try:
        actual, regs = parse_listing(variants["reflection"].get("assembly_listing"))
    except ValueError as error:
        return dict(out, reason=str(error))
    missing = set(decl.split()) - regs
    extra = regs - set(decl.split())
    status = "drift" if actual != group or extra else "possible_elision" if missing else "match"
    return dict(out, status=status, reflected_group=actual, group_mismatch=actual != group,
                reflected_registers=sorted(regs), declared_not_seen=sorted(missing),
                unexpected=sorted(extra))


def compare(report):
    if not isinstance(report, dict) or report.get("baseline_commit") != PIN:
        raise ValueError("wrong baseline")
    if (report.get("common_flags") != FLAGS or report.get("release_extra_flags") != ["-Qstrip_reflect"]
            or report.get("reflection_extra_flags") != ["-Fc", "<listing>"]):
        raise ValueError("unexpected DXC options")
    if not isinstance(report.get("results"), list):
        raise ValueError("expected results array")
    by_id = {}
    for row in report["results"]:
        h = row.get("shader") if isinstance(row, dict) else None
        if not isinstance(h, str) or h not in EXPECTED or h in by_id:
            raise ValueError("invalid, unexpected, or duplicate shader ID")
        by_id[h] = row
    records = [compare_row(h, by_id.get(h)) for h in EXPECTED]
    return {"baseline_commit": PIN, "dxc_version": report.get("dxc_version"),
            "scope": "Listing columns only. No runtime ABI, heap semantics, DXIL validation or performance proof.",
            "counts": {k: sum(r["status"] == k for r in records)
                       for k in ("match", "drift", "possible_elision", "unknown")},
            "results": records}


def no_duplicates(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit", type=Path, help="JSON produced by audit_dxc.py")
    path = parser.parse_args().audit
    try:
        result = compare(json.loads(path.read_bytes(), object_pairs_hook=no_duplicates))
    except (OSError, ValueError, RecursionError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    return int(result["counts"]["match"] != len(EXPECTED))


if __name__ == "__main__":
    sys.exit(main())
