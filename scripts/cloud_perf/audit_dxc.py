"""Compile the pinned public 12-shader inventory with an installed DXC; return JSON evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

PIN = "b41937665944205050d39aca516887a53b2796c9"
SHADERS = (
    "693d1d787d4a22eb", "7ec122fc9eedf367", "22f3f0f74693bff9",
    "221925bf9ed4e06e", "96ccb14ef981fd85", "0e64f14fae060d04",
    "002e93a6cc2aa355", "07c93bfb77fecebb", "dbdbf36298727135",
    "b1eb5db361c10621", "c07823591d4c66c0", "f0c91b4d2578f5bf",
)
INCLUDES = ("trace_shadow_rays.hlsli",)
FLAGS = ("-nologo", "-T", "cs_6_6", "-E", "main", "-HV", "2021", "-O3")


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=120, check=False)


def error_text(result, directory):
    message = (result.stderr or result.stdout).decode("utf-8", errors="replace")
    return message.replace(str(directory), "<scratch>")[:3000]


def read_blob(repo, name):
    result = run(["git", "--no-replace-objects", "-C", str(repo), "cat-file", "blob",
                  f"{PIN}:shaders/replace/{name}"], None)
    if result.returncode != 0:
        raise ValueError(f"missing pinned source {name} at {PIN}")
    return result.stdout


def compile_one(compiler, directory, shader):
    source = f"{shader}.compute.hlsl"
    runs = {}
    for variant in ("release", "reflection"):
        output = directory / f"{shader}.{variant}.dxil"
        listing = directory / f"{shader}.{variant}.txt"
        extra = ["-Qstrip_reflect"] if variant == "release" else ["-Fc", listing.name]
        result = run([str(compiler), *FLAGS, *extra, source, "-Fo", output.name], directory)
        item = {"status": "failed", "exit": result.returncode}
        if result.returncode == 0 and output.is_file():
            binary = output.read_bytes()
            if len(binary) >= 32 and binary.startswith(b"DXBC"):
                item.update(status="compiled", sha256=hashlib.sha256(binary).hexdigest(),
                            bytes=len(binary))
                if variant == "reflection":
                    if listing.is_file():
                        item["assembly_listing"] = listing.read_text(encoding="utf-8", errors="replace")
                    else:
                        item.update(status="failed", error="DXC did not write the reflection listing")
            else:
                item["error"] = "output is not a DXIL container"
        else:
            item["error"] = error_text(result, directory) or "DXC did not write the container"
        runs[variant] = item
    return {"shader": shader, "source_sha256": hashlib.sha256(
        (directory / source).read_bytes()).hexdigest(), "variants": runs}


def audit(repo, compiler):
    version = run([str(compiler), "--version"], None)
    if version.returncode != 0:
        raise ValueError("could not obtain installed DXC version")
    with tempfile.TemporaryDirectory(prefix="vodka-dxc-") as scratch:
        directory = Path(scratch)
        names = (*INCLUDES, *(f"{shader}.compute.hlsl" for shader in SHADERS))
        for name in names:
            (directory / name).write_bytes(read_blob(repo, name))
        results = [compile_one(compiler, directory, shader) for shader in SHADERS]
    return {
        "baseline_commit": PIN, "dxc_version": version.stdout.decode("utf-8", "replace").strip(),
        "common_flags": FLAGS, "release_extra_flags": ["-Qstrip_reflect"],
        "reflection_extra_flags": ["-Fc", "<listing>"],
        "not_verified": ["runtime ABI equivalence", "heap resource identity", "dispatch ordering",
                         "hardware timing", "IDxcValidator check of translated shaders"],
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True, help="checkout containing the pinned commit")
    parser.add_argument("--dxc", type=Path, required=True, help="absolute path to trusted installed DXC")
    args = parser.parse_args()
    if not args.dxc.is_absolute() or not args.dxc.is_file():
        parser.error("--dxc must be the absolute path to the installed executable")
    try:
        report = audit(args.repo.resolve(), args.dxc.resolve())
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"DXC audit unavailable: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return int(any(v["status"] != "compiled" for row in report["results"]
                   for v in row["variants"].values()))


if __name__ == "__main__":
    sys.exit(main())
