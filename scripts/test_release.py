"""Automated release testing for the packaged NihonSub.exe — no human needed.

Designed to run from WSL on the user's Windows machine (interop launches the
Windows exe), but works on any POSIX host with the exe reachable.

What it does:
1. Resolve + download the latest (or --tag) NihonSub.exe from GitHub Releases.
2. Run `NihonSub.exe selftest` via interop (each diagnostic check runs in an
   isolated subprocess inside the exe; results land as JSON files).
3. Parse nihonsub-selftest.json and print a PASS/FAIL verdict.

Usage:
    .venv/bin/python scripts/test_release.py [--tag vX.Y.Z] [--skip-download] [--with-model]

Exit code 0 = selftest PASS.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = "nabeelaqeel/nihonsub"
WIN_USER = "aqeel"  # /mnt/c/Users/<user>
TEST_DIR = Path(f"/mnt/c/Users/{WIN_USER}/nihonsub-test")


def latest_release(tag: str | None = None) -> tuple[str, str, int]:
    """Return (tag, download_url, size_bytes) for the exe asset."""
    url = f"https://api.github.com/repos/{REPO}/releases"
    if tag:
        url = f"https://api.github.com/repos/{REPO}/releases/tags/{tag}"
    with urllib.request.urlopen(url, timeout=60) as resp:
        releases = json.loads(resp.read().decode())
    rel = releases[0] if not tag else releases
    for asset in rel.get("assets", []):
        if asset["name"] == "NihonSub.exe":
            return rel["tag_name"], asset["browser_download_url"], asset["size"]
    raise SystemExit(f"No NihonSub.exe asset found in release {rel.get('tag_name')}")


def download(url: str, dest: Path, size: int) -> None:
    print(f"downloading {dest.name} ({size // 1024 // 1024} MB)…")
    last = [-1]

    def hook(blocks: int, block_size: int, total: int) -> None:
        done = blocks * block_size
        pct = done * 100 // max(total, 1)
        if pct >= last[0] + 10:
            last[0] = pct
            print(f"  {pct}%")

    urllib.request.urlretrieve(url, dest, reporthook=hook)
    assert dest.stat().st_size == size, "download truncated"


def run_selftest(exe: Path, workdir: Path, with_model: bool) -> tuple[bool, dict]:
    cmd = [str(exe), "selftest"]
    if with_model:
        cmd += ["--", "--selftest_model"]
    print(f"running: {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=str(workdir), timeout=900)
    report_path = workdir / "nihonsub-selftest.json"
    if not report_path.exists():
        print(f"selftest produced no report (exit {proc.returncode})")
        return False, {}
    report = json.loads(report_path.read_text(encoding="utf-8"))
    return bool(report.get("ok")), report


def show(report: dict) -> None:
    print(f"\nfrozen={report.get('frozen')}  platform={report.get('platform_system')}")
    for c in report.get("checks", []):
        mark = "PASS" if c["ok"] else "FAIL"
        print(f"[{mark}] {c['name']}")
        print(f"       {c.get('detail', '')[:160]}")
        if not c["ok"] and c.get("traceback"):
            print("       " + "\n       ".join(c["traceback"].splitlines()[-6:]))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", default=None, help="release tag (default: latest)")
    parser.add_argument("--skip-download", action="store_true")
    parser.add_argument(
        "--with-model", action="store_true",
        help="also load the whisper model inside the exe (heavy, downloads)",
    )
    args = parser.parse_args()

    tag, url, size = latest_release(args.tag)
    print(f"release {tag}")

    TEST_DIR.mkdir(parents=True, exist_ok=True)
    exe = TEST_DIR / "NihonSub.exe"
    if not args.skip_download:
        download(url, exe, size)
    elif not exe.exists():
        raise SystemExit(f"--skip-download but {exe} missing")

    ok, report = run_selftest(exe, TEST_DIR, args.with_model)
    show(report)
    print("\nVERDICT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
