"""GUI entry point: `python -m src.app` (or the `nihonsub-app` script).

Launches the Kaguya-styled caption overlay and the live capture pipeline.
Runs fully local: faster-whisper + silero-vad, like CLI live mode.

IMPORTANT: keep module-level imports minimal (stdlib + fire). The
--selftest-check interception must run BEFORE any heavy import — a Qt
check subprocess that has already imported torch segfaults (torch's
native libs must not load before Qt initializes).
"""

from __future__ import annotations

import signal
import sys
from datetime import datetime
from pathlib import Path

import fire


def app_command(
    model_size: str = "small",
    output: str | None = None,
    width: int = 560,
    font_size: int = 26,
    demo: bool = False,
    selftest: bool = False,
    selftest_model: bool = False,
) -> None:
    """Run the caption overlay (live system-audio captions).

    model_size: whisper model (small default for latency; medium = quality)
    output:     optional SRT path; auto-names data/output/live_<timestamp>.srt
    width:      initial overlay width in px
    font_size:  caption font size in px
    demo:       show the UI with scripted captions, no audio capture
    selftest:   run frozen-build diagnostics (no GUI); exits 0/1
    selftest_model: with --selftest, also load the whisper model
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

    signal.signal(signal.SIGINT, signal.SIG_DFL)  # Ctrl+C quits cleanly
    code = qt_app.exec()
    controller.stop()
    if srt_path is not None:
        print(f"SRT saved to: {srt_path.resolve()}")
    return code


def selftest_entry(load_model: bool = False) -> None:
    """`NihonSub.exe selftest [-- --selftest_model]` — frozen diagnostics."""
    from src.app.selftest import selftest_command

    selftest_command(load_model=load_model)


def main() -> None:
    # Isolated selftest check: intercept BEFORE fire and BEFORE any heavy
    # import (frozen exe relaunches itself with --selftest-check <name>;
    # one segfaulting check must not take down the report, and the Qt
    # child must not inherit a torch-loaded process).
    if len(sys.argv) >= 3 and sys.argv[1] == "--selftest-check":
        from src.app.selftest import run_single_check_entry

        run_single_check_entry(sys.argv[2])  # always os._exit()s

    fire.Fire({
        "app": app_command,
        "selftest": selftest_entry,
        "default": app_command,
    })


if __name__ == "__main__":
    main()
