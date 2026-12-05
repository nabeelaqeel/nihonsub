"""GUI entry point: `python -m src.app` (or the `nihonsub-app` script).

Launches the Kaguya-styled caption overlay and the live capture pipeline.
Runs fully local: faster-whisper + silero-vad, like CLI live mode.
"""

from __future__ import annotations

import signal
import sys
from pathlib import Path

import fire
from PySide6.QtWidgets import QApplication

from src.app.controller import OverlayController
from src.app.overlay import CaptionOverlay


def app_command(
    model_size: str = "small",
    output: str | None = None,
    width: int = 560,
    font_size: int = 26,
    demo: bool = False,
) -> int:
    """Run the caption overlay (live system-audio captions).

    model_size: whisper model (small default for latency; medium = quality)
    output:     optional SRT path; auto-names data/output/live_<timestamp>.srt
    width:      initial overlay width in px
    font_size:  caption font size in px
    demo:       show the UI with scripted captions, no audio capture
    """
    srt_path = Path(output) if output else None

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


def main() -> None:
    fire.Fire({"app": app_command, "default": app_command})


if __name__ == "__main__":
    main()
