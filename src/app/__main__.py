"""GUI entry point: `python -m src.app` (or the `nihonsub-app` script).

Launches the Kaguya-styled caption overlay and the live capture pipeline.
Runs fully local: faster-whisper + silero-vad, like CLI live mode.

Why manual arg parsing instead of fire: windowed PyInstaller builds have
sys.stdout = None, and fire's result-display path calls
`sys.stdout.isatty()` → 'NoneType' object has no attribute 'isatty' —
a crash dialog every time the window closed gracefully. The nihonsub
console CLI (src/__main__.py) keeps fire; it always has a real console.

The --selftest-check interception must run BEFORE any heavy import: a Qt
check subprocess that has already imported torch segfaults (torch native
libs must not load before Qt initializes).
"""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path

USAGE = """usage: NihonSub.exe [app|selftest] [options]

app options (default command):
  --model_size SIZE    whisper model (small default; medium = quality)
  --output PATH        write SRT here while showing captions
  --width N            initial overlay width in px (default 560)
  --font_size N        caption font size in px (default 26)
  --demo               scripted captions, no audio capture
  --auto_quit N        quit gracefully after N seconds

selftest options:
  --selftest_model     also load the whisper model (heavy, downloads)
"""


def _null_console_if_windowed() -> None:
    """Windowed builds have stdout/stderr = None — point them at devnull.

    Without this, any library that prints (or probes isatty) crashes the
    way fire did in v0.3.5.
    """
    if getattr(sys, "frozen", False) and sys.stdout is None:
        import io

        devnull = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        sys.stdout = devnull
        sys.stderr = devnull
        sys.stdin = io.StringIO()


def _parse_args(argv: list[str]) -> dict:
    """Minimal parser for the GUI CLI. Returns command + options."""
    opts: dict = {
        "command": "app",
        "model_size": "small",
        "output": None,
        "width": 560,
        "font_size": 26,
        "demo": False,
        "selftest_model": False,
    }
    bool_flags = {"demo", "selftest_model"}
    int_flags = {"width", "font_size"}
    float_flags = {"auto_quit"}
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in ("app", "selftest"):
            opts["command"] = arg
        elif arg == "--":
            pass  # legacy fire-style passthrough
        elif arg.startswith("--"):
            name = arg[2:].replace("-", "_")
            if name in bool_flags:
                opts[name] = True
            elif name in ("selftest",):
                opts["command"] = "selftest"
            elif name in int_flags and i + 1 < len(argv):
                opts[name] = int(argv[i + 1])
                i += 1
            elif name in ("model_size", "output") and i + 1 < len(argv):
                opts[name] = argv[i + 1]
                i += 1
            elif name in float_flags and i + 1 < len(argv):
                opts[name] = float(argv[i + 1])
                i += 1
            else:
                raise SystemExit(f"unknown or incomplete option: {arg}\n{USAGE}")
        elif arg in ("-h", "--help"):
            raise SystemExit(USAGE)
        else:
            raise SystemExit(f"unexpected argument: {arg}\n{USAGE}")
        i += 1
    return opts


def app_command(
    model_size: str = "small",
    output: str | None = None,
    width: int = 560,
    font_size: int = 26,
    demo: bool = False,
    selftest: bool = False,
    selftest_model: bool = False,
    auto_quit: float | None = None,
) -> None:
    """Run the caption overlay (live system-audio captions).

    auto_quit: quit gracefully after N seconds (used by release tests to
    exercise the same close path as the window's X button, deterministically)
    """
    if selftest:
        from src.app.selftest import selftest_command

        selftest_command(load_model=selftest_model)
        return

    srt_path = Path(output) if output else None

    # Crash logging: windowed builds have no console — every unhandled
    # error and hard crash is recorded next to the exe so failures are
    # diagnosable without a terminal. The file handle must stay open for
    # the app's lifetime (faulthandler writes to it asynchronously).
    import faulthandler
    import traceback
    from datetime import datetime

    crash_log = (
        Path(sys.executable).parent / "NihonSub-crash.log"
        if getattr(sys, "frozen", False)
        else Path.cwd() / "NihonSub-crash.log"
    )
    crash_fh = crash_log.open("a", encoding="utf-8")

    def _log_crash(exc_type, exc, tb) -> None:
        stamp = datetime.now().isoformat(timespec="seconds")
        crash_fh.write(
            f"\n=== crash {stamp} ===\n"
            + "".join(traceback.format_exception(exc_type, exc, tb))
        )
        crash_fh.flush()

    sys.excepthook = _log_crash
    faulthandler.enable(file=crash_fh)

    from PySide6.QtWidgets import QApplication

    from src.app.controller import OverlayController
    from src.app.overlay import CaptionOverlay

    qt_app = QApplication.instance() or QApplication(sys.argv)
    overlay = CaptionOverlay(model_size=model_size, font_size=font_size, width=width)
    overlay.show()

    controller = OverlayController(
        overlay, model_size=model_size, srt_path=srt_path, demo=demo, parent=overlay
    )
    controller.start()

    if auto_quit is not None and auto_quit > 0:
        from PySide6.QtCore import QTimer

        def _graceful_auto_close() -> None:
            overlay.close()
            qt_app.quit()

        QTimer.singleShot(int(auto_quit * 1000), _graceful_auto_close)

    signal.signal(signal.SIGINT, signal.SIG_DFL)  # Ctrl+C quits cleanly
    qt_app.exec()
    controller.stop()
    try:
        if srt_path is not None:
            print(f"SRT saved to: {srt_path.resolve()}")
    except Exception:
        pass  # stdout can still be a devnull shim; never crash at close


def selftest_entry(load_model: bool = False) -> None:
    """`NihonSub.exe selftest [--selftest_model]` — frozen diagnostics."""
    from src.app.selftest import selftest_command

    selftest_command(load_model=load_model)


def main() -> None:
    _null_console_if_windowed()

    # Isolated selftest check: intercept BEFORE anything heavy (frozen exe
    # relaunches itself with --selftest-check <name>; one segfaulting check
    # must not take down the report, and the Qt child must not inherit a
    # torch-loaded process).
    if len(sys.argv) >= 3 and sys.argv[1] == "--selftest-check":
        from src.app.selftest import run_single_check_entry

        run_single_check_entry(sys.argv[2])  # always os._exit()s

    opts = _parse_args(sys.argv[1:])
    command = opts.pop("command")

    if command == "selftest":
        selftest_entry(load_model=opts.pop("selftest_model"))
        return

    app_command(**opts)


if __name__ == "__main__":
    main()
