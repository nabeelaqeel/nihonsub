"""Frozen-app self-diagnostics for the packaged NihonSub.exe.

Architecture: the parent process runs each check in an ISOLATED subprocess
(the exe relaunches itself with `--selftest-check <name>`; in dev it uses
`python -m src.app`). Each child writes its own result JSON and calls
os._exit() — a segfault or hang in one check (torch + Qt native libs can
tear down badly together) cannot corrupt the report. The parent aggregates
results into `nihonsub-selftest.json` / `.txt` next to the exe (frozen) or
in the report dir (dev) and exits 0 (all pass) / 1 (any failure).

stdout is None in windowed builds — files and exit codes are the contract.
"""

from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

CHECK_TIMEOUT_S = 240.0


# ── Check implementations (each runs in its own subprocess) ──────────

def check_runtime() -> str:
    return (
        f"python {platform.python_version()}, frozen={bool(getattr(sys, 'frozen', False))}, "
        f"executable={Path(sys.executable).name}"
    )


def check_ml_imports() -> str:
    import torch

    info = f"torch {torch.__version__}, cuda={torch.cuda.is_available()}"
    import ctranslate2

    return info + f", ctranslate2 {ctranslate2.__version__}"


def check_faster_whisper() -> str:
    from faster_whisper import WhisperModel  # noqa: F401
    from faster_whisper.audio import decode_audio  # noqa: F401

    import faster_whisper

    return f"faster-whisper {faster_whisper.__version__} importable"


def check_silero_vad() -> str:
    import torch
    import silero_vad

    model = silero_vad.load_silero_vad()
    chunk = torch.zeros(512, dtype=torch.float32).unsqueeze(0)
    prob = model(chunk, 16000).item()
    try:
        from importlib.metadata import version

        ver = version("silero-vad")
    except Exception:
        ver = "unknown"  # metadata may be absent in frozen builds
    return f"silero-vad {ver} loaded, forward prob={prob:.4f}"


def check_gui_offscreen() -> str:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication

    import PySide6

    from src.app.overlay import CaptionOverlay
    from src.app.theme import register_bundled_fonts

    # Bundled platform plugins — a missing qwindows.dll makes the real
    # (non-offscreen) GUI fail to start at all on end-user machines.
    from PySide6.QtCore import QLibraryInfo

    platforms_dir = Path(
        QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath)
    ) / "platforms"
    plugin_names = sorted(p.name for p in platforms_dir.glob("*")) if platforms_dir.exists() else []

    qt_app = QApplication.instance() or QApplication(sys.argv)
    font_ok = register_bundled_fonts()  # AFTER the app exists (order-sensitive)
    overlay = CaptionOverlay(model_size="small")
    overlay.set_captions(current="テスト表示", previous="前の行")
    pixmap = overlay.grab()
    assert pixmap.width() > 0 and pixmap.height() > 0, "overlay grab is empty"
    families = QFontDatabase.families()
    font_visible = any("Noto Sans JP" in fam for fam in families)
    return (
        f"offscreen overlay {pixmap.width()}x{pixmap.height()}, "
        f"bundled font registered={font_ok}, visible={font_visible}, "
        f"platform plugins={plugin_names}"
    )


def check_whisper_model() -> str:
    from src.transcription.engine import load_model

    model = load_model("small", "cpu")
    return f"whisper 'small' loaded on cpu: {type(model).__name__}"


CHECKS: dict[str, callable] = {
    "runtime": check_runtime,
    "imports-torch-ctranslate2": check_ml_imports,
    "imports-faster-whisper": check_faster_whisper,
    "silero-vad": check_silero_vad,
    "pyside6-overlay-font": check_gui_offscreen,
    "whisper-model-load": check_whisper_model,  # opt-in (heavy download)
}

BASE_CHECKS = [
    "runtime",
    "imports-torch-ctranslate2",
    "imports-faster-whisper",
    "silero-vad",
    "pyside6-overlay-font",
]


# ── Report plumbing ──────────────────────────────────────────────────

def report_dir() -> Path:
    override = os.environ.get("NIHONSUB_SELFCHECK_DIR")
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path.cwd()


def _result_file(name: str) -> Path:
    safe = re.sub(r"[^a-z0-9-]", "_", name)
    return report_dir() / f"nihonsub-selfcheck-{safe}.json"


def run_single_check_entry(name: str) -> None:
    """Child entry: run ONE check, write its result file, os._exit."""
    result: dict = {"name": name, "ok": False, "detail": "", "traceback": ""}
    try:
        detail = CHECKS[name]()
        result = {"name": name, "ok": True, "detail": detail, "traceback": ""}
    except BaseException as exc:  # noqa: BLE001 — must record, not crash
        result = {
            "name": name,
            "ok": False,
            "detail": f"{type(exc).__name__}: {exc}",
            "traceback": traceback.format_exc(),
        }
    try:
        _result_file(name).write_text(
            json.dumps(result, ensure_ascii=False), encoding="utf-8"
        )
    except Exception:
        pass
    sys.stdout.flush()
    os._exit(0 if result["ok"] else 1)


def _child_command(name: str) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--selftest-check", name]
    return [sys.executable, "-m", "src.app", "--selftest-check", name]


def aggregate(check_results: list[dict], extra: dict) -> dict:
    return {
        "when": datetime.now(timezone.utc).isoformat(),
        "ok": all(c["ok"] for c in check_results),
        "checks": check_results,
        "python": platform.python_version(),
        "frozen": bool(getattr(sys, "frozen", False)),
        **extra,
    }


def write_report(report: dict) -> tuple[Path, Path]:
    base = report_dir()
    json_path = base / "nihonsub-selftest.json"
    txt_path = base / "nihonsub-selftest.txt"
    json_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    lines = [
        f"NihonSub selftest  {report['when']}  frozen={report['frozen']}",
        f"overall: {'PASS' if report['ok'] else 'FAIL'}",
        "",
    ]
    for c in report["checks"]:
        lines.append(f"[{'PASS' if c['ok'] else 'FAIL'}] {c['name']}")
        lines.append(f"       {c['detail']}")
        if not c["ok"] and c.get("traceback"):
            lines.extend("       " + t for t in c["traceback"].splitlines()[-8:])
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, txt_path


def run_selftest(load_model: bool = False) -> dict:
    """Parent: spawn one subprocess per check, aggregate into a report."""
    names = BASE_CHECKS + (["whisper-model-load"] if load_model else [])
    results: list[dict] = []
    env = dict(os.environ, NIHONSUB_SELFCHECK_DIR=str(report_dir()))

    for name in names:
        target = _result_file(name)
        if target.exists():
            target.unlink()
        try:
            proc = subprocess.run(
                _child_command(name),
                capture_output=True,
                timeout=CHECK_TIMEOUT_S,
                env=env,
            )
            code = proc.returncode
        except subprocess.TimeoutExpired:
            code = -1
        result: dict = {"name": name, "ok": code == 0, "detail": "", "traceback": ""}
        if target.exists():
            try:
                stored = json.loads(target.read_text(encoding="utf-8"))
                result.update({k: stored.get(k, "") for k in ("detail", "traceback")})
                result["ok"] = bool(stored.get("ok", False))
            except Exception as exc:
                result["detail"] = f"unreadable result file: {exc}"
        else:
            result["detail"] = f"no result file (exit {code})"
        if code == -1:
            result["detail"] = f"TIMEOUT after {CHECK_TIMEOUT_S:.0f}s"
        results.append(result)

    for stale in report_dir().glob("nihonsub-selfcheck-*.json"):
        stale.unlink()

    return aggregate(results, {"platform_system": platform.system()})


def selftest_command(load_model: bool = False) -> None:
    """CLI entry: run diagnostics and exit 0/1."""
    report = run_selftest(load_model=load_model)
    json_path, txt_path = write_report(report)
    try:
        print(f"selftest {'PASS' if report['ok'] else 'FAIL'} -> {json_path}")
    except Exception:
        pass  # sys.stdout is None in windowed builds
    raise SystemExit(0 if report["ok"] else 1)
