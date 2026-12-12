"""Run the isolated Vodka acceptance lane. Use a disposable, offline workspace."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

PIN = "b41937665944205050d39aca516887a53b2796c9"
KIT = {
    "cloud_checks.py": "457d0e50d260c776f71a96ba93fb326c78fa97229ef319615a8adba238f74d4b",
    "baseline.json": "b03d4d568f3dffdd6744ff278bf0a734c02708524589b78cbba6a29e1263e2f0",
}
PYTHON = [sys.executable, "-I", "-B"]
CARGO = ["cargo", "test", "--locked", "--offline", "--lib", "-p"]
SWITCH = "LARP_FAULT_OFFSET_GUARD"


def verify_kit(kit):
    for name, digest in KIT.items():
        file = kit / name
        if file.is_symlink() or hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise ValueError(f"wrong kit bytes: {name}; use the original ZIP")


def new_output(target, roots):
    target = target.resolve()
    if any(target.is_relative_to(root.resolve()) for root in roots):
        raise ValueError("use a fresh output directory outside both checkouts and kit")
    target.mkdir(exist_ok=False)
    return target


class Run:
    def __init__(self, output):
        self.output = output
        self.report = {
            "python": platform.python_version(), "system": platform.system(),
            "architecture": platform.machine(), "baseline_pin": PIN,
            "commands": [], "portable": "not run", "hardware": "not run",
            "native": {k: "not run" for k in ["Rust", "SDK", "DXC", "MSVC", "DXIL"]},
        }
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith(
            ("GIT_", "LARP_", "CARGO_", "RUSTUP_", "RUSTFLAGS", "VODKA_"))}
        self.env.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="",
                        GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1",
                        GIT_CONFIG_GLOBAL=os.devnull, CARGO_NET_OFFLINE="true")
        self.temp = output / "scratch"
        self.temp.mkdir()
        self.env.update(TMPDIR=str(self.temp), TEMP=str(self.temp), TMP=str(self.temp))

    def step(self, name, cwd, args, *, extra=None, timeout=180):
        args = list(map(str, args))
        item = {"step": name, "argv": args, "exit": None}
        self.report["commands"].append(item)
        try:
            result = subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, env=self.env | (extra or {}),
                                    timeout=timeout, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            item["error"] = str(e)
            raise
        item["exit"] = result.returncode
        stdout = result.stdout.decode("utf-8", "replace")
        stderr = result.stderr.decode("utf-8", "replace")
        (self.output / (name + ".txt")).write_text(stdout + "\n" + stderr, encoding="utf-8")
        if result.returncode:
            raise ValueError(f"{name} returned {result.returncode}; see {name}.txt")
        return stdout.strip()

    def checkout(self, role, directory):
        git = ["git", "--no-replace-objects", "-c", "core.fsmonitor=false"]
        sha = self.step(role + "-sha", directory, git + ["rev-parse", "--verify", "HEAD"])
        if role == "baseline" and sha != PIN:
            raise ValueError(f"pin mismatch: {sha} != {PIN}")
        if self.step(role + "-clean", directory, git + [
                "status", "--porcelain=v1", "--untracked-files=all"]):
            raise ValueError(f"{role} is not clean")
        if role == "candidate":
            self.step("candidate-history", directory, git + ["merge-base", "--is-ancestor", PIN, sha])
        self.report[role + "_commit"] = sha

    def portable(self, base, candidate, kit):
        self.report["git"] = self.step("git-version", kit, ["git", "--version"])
        verify_kit(kit)
        self.checkout("baseline", base)
        self.step("kit", kit, PYTHON + ["cloud_checks.py"])
        self.step("source", kit, PYTHON + ["cloud_checks.py", "--repo", base])
        self.checkout("candidate", candidate)
        scripts = candidate / "scripts/cloud_perf"
        reviews = candidate / "reviews/cloud-shader-plan"
        tests = [
            ("fault", scripts / "fault/test_fault.py", ["--repo", candidate]),
            ("legacy", reviews / "arithmetic/test_legacy_mul.py", []),
            ("contracts", reviews / "rendering/check_shader_contracts.py", ["--repo", base]),
            ("decisions", reviews / "rendering/test_shader_decisions.py", []),
            ("metrics", scripts / "test_frame_metrics.py", []),
            ("dxc-fixtures", scripts / "test_audit_dxc.py", []),
            ("followups", reviews / "arithmetic/test_followups.py", []),
            ("eligibility", scripts / "test_eligibility.py", []),
        ]
        for name, script in [
            ("strict-draft", scripts / "draft/test_strict_mul_select.py"),
            ("repeat-blocks", scripts / "test_repeated_blocks.py"),
            ("dxc-comparison", scripts / "test_compare_dxc.py"),
        ]:
            if script.is_file():
                tests.append((name, script, []))
        for name, script, args in tests:
            self.step(name, script.parent, PYTHON + [script.name, *args])
        verify_kit(kit)
        self.report["portable"] = "passed"

    def native(self, base, candidate, cache):
        if platform.system() != "Windows" or platform.machine().lower() not in {"amd64", "x86_64"}:
            raise ValueError("--native-cache requires an isolated Windows x64 build worker")
        # A direct, prestaged toolchain on PATH is required (not rustup proxies).
        for name in ["cargo", "rustc", "cl", "link", "dxc", "powershell"]:
            path = shutil.which(name)
            if not path or (name in ("rustc", "cargo") and
                            Path(path).parent.joinpath("rustup.exe").exists()):
                raise ValueError(f"stage the native {name} executable first")
        if not (cache / "registry").is_dir() or not self.env.get("WindowsSDKVersion"):
            raise ValueError("stage Cargo cache and initialize the SDK developer shell first")
        self.env["CARGO_HOME"] = str(cache)
        rust = self.step("rust-version", base, ["rustc", "-vV"])
        if "release: 1.98.1" not in rust.splitlines() or "host: x86_64-pc-windows-msvc" not in rust.splitlines():
            raise ValueError("expected Rust 1.98.1 x64 MSVC")
        info = self.report["native"]
        info["Rust"] = rust
        info["Cargo"] = self.step("cargo-version", base, ["cargo", "--version"])
        info["SDK"] = self.env["WindowsSDKVersion"]
        info["DXC"] = self.step("dxc-version", base, ["dxc", "--version"])
        info["MSVC"] = self.env.get("VCToolsVersion", "version unknown")
        for role, root in (("baseline", base), ("candidate", candidate)):
            out = self.output / role
            out.mkdir()
            env = {"CLOUD_OUTPUT": str(out), "CARGO_TARGET_DIR": str(out / "target")}
            self.step(role + "-cache", root, ["cargo", "metadata", "--locked", "--offline",
                      "--format-version", "1"], extra=env)
            self.step(role + "-shader", root, CARGO + ["larp-shader"], extra=env, timeout=3600)
            self.step(role + "-runtime", root, ["powershell", "-NoProfile", "-NonInteractive",
                      "-File", "scripts/check.ps1", "-Scope", "Runtime"], extra=env, timeout=3600)
        for name, package, test, flags, mode in [
            ("unset", "larp-shader", "fault_offset_placement_before_and_after_cleanup", [], {}),
            ("enabled", "larp-shader", "fault_offset_placement_before_and_after_cleanup", [], {SWITCH: "1"}),
            ("rollback", "larp-shader", "fault_offset_placement_before_and_after_cleanup", [], {}),
            ("validator", "larp-shader", "fault_offset_validates_both_containers", ["--", "--ignored"], {}),
            ("cache-keys", "larp-gpu", "fault_offset_cache_keys", ["--", "--ignored"], {}),
        ]:
            text = self.step(name, candidate, CARGO + [package, test, *flags],
                             extra=env | mode, timeout=3600)
            if "1 passed;" not in text or test not in text:
                raise ValueError(f"{name} did not run the named test")
            if name == "validator":
                info["DXIL"] = "synthetic containers validated"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("baseline", "kit", "output"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--candidate", type=Path, default=Path(__file__).resolve().parents[2])
    p.add_argument("--native-cache", type=Path,
                   help="opt in to Windows checks using a prepared isolated Cargo home")
    args = p.parse_args()
    base, candidate, kit = (v.resolve() for v in (args.baseline, args.candidate, args.kit))
    try:
        if base == candidate:
            raise ValueError("baseline and candidate must be separate")
        output = new_output(args.output, [base, candidate, kit])
        run = Run(output)
    except (OSError, ValueError) as e:
        p.error(str(e))
    try:
        run.portable(base, candidate, kit)
        if args.native_cache:
            run.native(base, candidate, args.native_cache.resolve())
        run.report["status"] = "requested checks passed"
        code = 0
    except (OSError, ValueError, subprocess.TimeoutExpired) as err:
        run.report.update(status="stopped", error=str(err))
        print(err, file=sys.stderr)
        code = 1
    path = output / "results.json"
    path.write_text(json.dumps(run.report, indent=2) + "\n", encoding="utf-8")
    print(f"{run.report['status']}: {path}")
    return code


if __name__ == "__main__":
    sys.exit(main())
