"""Offline review labels for explicit, synthetic graphics facts (Python 3.10+)."""
import argparse
import json
import os
import re
import stat
import sys

MAX_BYTES = 1 << 20
MAX_CASES = 512
MAX_FIELDS = 64
MAX_DEPTH = 16
ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}")

# Positive evidence and disqualifiers. No tri-state or integer accepted as a bool.
COMMON = "moving edge disocclusion camera_cut new_surface transition".split()
RULES = {
    "sun": ("far static stable raster_valid depth_match bias_match space_match "
            "cascade_match bounds_ok age_ok filter_match coverage ordering_ok".split(),
            COMMON + "near character vehicle wind_foliage moving_caster".split()),
    "local": ("static stable hit_valid all_occluders_visible coverage ordering_ok "
              "atlas_match twin_match history_match".split(),
              COMMON + "off_screen headlight moving_caster".split()),
    "ssr": ("opaque rough hit same_surface stable color confidence history_valid "
            "available_before_decision reprojection_or_current wave_safe".split(),
            COMMON + "hole glass mirror vehicle_paint wet_road water".split()),
}


class InvalidEvidence(ValueError):
    """There is no unambiguous batch to evaluate."""


def expected(family):
    """Only one truth assignment can qualify; no defaults from these templates."""
    required, blocked = RULES[family]
    return {**dict.fromkeys(required, True), **dict.fromkeys(blocked, False)}


def explain(family, facts):
    """Return every reason to preserve the original, in stable order."""
    if type(family) is not str or family not in RULES:
        return [{"field": "family", "reason": "unknown_family"}]
    if type(facts) is not dict:
        return [{"field": "facts", "reason": "missing_or_not_object"}]
    if len(facts) > MAX_FIELDS:
        raise InvalidEvidence("too many facts in a case")
    if any(type(k) is not str or not ID.fullmatch(k) for k in facts):
        raise InvalidEvidence("invalid fact name")

    reasons = []
    goal = expected(family)
    for field, desired in goal.items():
        if field not in facts:
            code = "missing"
        elif facts[field] is None:
            code = "unknown"
        elif type(facts[field]) is not bool:
            code = "not_boolean"
        elif facts[field] is desired:
            continue
        else:
            code = "required_false" if desired else "blocker_present"
        reasons.append({"field": field, "reason": code})
    for field in sorted(facts.keys() - goal.keys()):
        reasons.append({"field": field, "reason": "unrecognized_fact"})
    return reasons


def evaluate(batch):
    if (type(batch) is not dict or set(batch) != {"version", "cases"}
            or type(batch["version"]) is not int or batch["version"] != 1):
        raise InvalidEvidence("expected exactly version 1 and cases")
    cases = batch["cases"]
    if type(cases) is not list or not 1 <= len(cases) <= MAX_CASES:
        raise InvalidEvidence("expected 1–512 cases")
    seen, results = set(), []
    for row in cases:
        if type(row) is not dict or row.keys() - {"id", "family", "facts"}:
            raise InvalidEvidence("invalid case structure")
        name = row.get("id")
        if type(name) is not str or not ID.fullmatch(name) or name in seen:
            raise InvalidEvidence("invalid or duplicate case id")
        seen.add(name)
        family = row.get("family")
        reasons = explain(family, row.get("facts"))
        results.append({"id": name, "family": family if isinstance(family, str)
                        and family in RULES else None,
                        "label": "original" if reasons else "review", "reasons": reasons})
    return {"version": 1, "dry_run": True, "results": results}


def unique_pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise InvalidEvidence("duplicate JSON key")
        obj[key] = value
    return obj


def reject_constant(_):
    raise InvalidEvidence("non-JSON constant")


def read_batch(source):
    data = source.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise InvalidEvidence("input exceeds 1 MiB")
    # Bound nesting before invoking a recursive decoder, independent of the
    # interpreter's recursion limit. UTF-8 continuation bytes cannot be syntax.
    depth = 0
    quoted = escaped = False
    for byte in data:
        if quoted:
            if escaped:
                escaped = False
            elif byte == ord("\\"):
                escaped = True
            elif byte == ord('"'):
                quoted = False
        elif byte == ord('"'):
            quoted = True
        elif byte in b"[{":
            depth += 1
            if depth > MAX_DEPTH:
                raise InvalidEvidence("excessive nesting")
        elif byte in b"]}":
            depth -= 1
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=unique_pairs,
                          parse_constant=reject_constant)
    except InvalidEvidence:
        raise
    except (ValueError, RecursionError) as exc:
        raise InvalidEvidence("invalid UTF-8 JSON or excessive nesting") from exc


def open_fixture(name):
    # Require a named, regular file. Avoid blocking on FIFOs on POSIX.
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(name, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise InvalidEvidence("fixture must be a regular file")
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("fixture", nargs="?", help="explicit UTF-8 JSON fixture or - for stdin")
    group.add_argument("--rules", action="store_true", help="describe required evidence")
    args = parser.parse_args()
    try:
        if args.rules:
            out = {"version": 1, "families": {
                family: {"must_be_true": req, "must_be_false": blocked}
                for family, (req, blocked) in RULES.items()}}
        elif args.fixture == "-":
            out = evaluate(read_batch(sys.stdin.buffer))
        else:
            with open_fixture(args.fixture) as stream:
                out = evaluate(read_batch(stream))
    except InvalidEvidence as exc:
        print("Invalid evidence:", exc, file=sys.stderr)
        return 2
    except OSError:
        print("Cannot read fixture. Supply a regular file or - for stdin.", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
