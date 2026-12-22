"""Verify a committed stage with the official harness from WSL 2."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

DOCKER_BRIDGE = """#!/usr/bin/env python3
import os
import subprocess
import sys

args = []
for arg in sys.argv[1:]:
    if arg.startswith("/mnt/"):
        path, sep, suffix = arg.partition(":")
        arg = subprocess.check_output(["wslpath", "-w", path], text=True).strip() + sep + suffix
    args.append(arg)
os.execvp("docker.exe", ["docker.exe", *args])
"""


def verify(report, track, stage, revision):
    expected = {
        "revision": revision, "track": track, "implementation_stage": str(stage),
        "mode": "isolated", "state": "completed", "claimed_stage": str(stage),
    }
    for key, value in expected.items():
        if report.get(key) != value:
            raise ValueError(f"{key}: expected {value}, got {report.get(key)}")
    for number in range(1, stage + 1):
        suite = str(number)
        counts = report["checks"][suite]
        if (report["stages"][suite] != "pass" or counts["collected"] <= 0
                or counts["passed"] != counts["collected"]):
            raise ValueError(f"Suite {suite} failed the full-pass release policy")
    if stage < 4 and (track, stage) != ("toy", 2):
        probe = report.get("probe") or {}
        if probe.get("suite") != str(stage + 1) or probe.get("status") != "fail":
            raise ValueError("Expected a completed, failing next-stage probe")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("track", choices=["toy", "exposure"])
    parser.add_argument("stage", type=int, choices=range(1, 5))
    parser.add_argument("revision", help="full lowercase Git commit SHA")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    args = parser.parse_args()
    if not re.fullmatch("[0-9a-f]{40}", args.revision):
        parser.error("Supply the full 40-character commit SHA")
    kickoff = Path(__file__).resolve().parents[2] / "starfield-buildathon-2026"
    python = Path.home() / ".venvs/df-kickoff/bin/python"
    repo = args.repo.resolve()
    checks = repo.parent / "checks"
    checks.mkdir(exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix=f"{args.track}-s{args.stage}-", dir=checks))
    clone = run / "checkout"
    print(f"Evidence: ../checks/{run.name}/report", flush=True)
    subprocess.run(["git", "clone", "--no-local", "--no-checkout", str(repo), str(clone)], check=True)
    subprocess.run(["git", "checkout", "--detach", args.revision], cwd=clone, check=True)
    env = os.environ.copy()
    native = shutil.which("docker") and subprocess.run(
        ["docker", "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ).returncode == 0
    if not native and shutil.which("docker.exe"):
        # Docker Desktop's Windows CLI needs Windows paths for build contexts and mounts.
        bridge = run / "bin"
        bridge.mkdir()
        adapter = bridge / "docker"
        adapter.write_text(DOCKER_BRIDGE, encoding="utf-8")
        adapter.chmod(0o755)
        env["PATH"] = str(bridge) + os.pathsep + env["PATH"]
    subprocess.run([str(python), "-m", "harness", "run", "--track", args.track,
                    "--repo", str(clone), "--stage", str(args.stage), "--mode", "isolated",
                    "--out", str(run / "report")], cwd=kickoff, env=env, check=True)
    report = json.loads((run / "report/report.json").read_text())
    verify(report, args.track, args.stage, args.revision)
    print(f"Verified {args.track} stage {args.stage} at {args.revision}")


if __name__ == "__main__":
    main()
