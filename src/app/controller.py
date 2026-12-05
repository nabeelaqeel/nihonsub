"""Bridge between the transcription pipeline and the Qt overlay.

Runs LiveStream + AudioCapture on daemon threads (same model as the CLI live
mode), drains the display queue with a QTimer on the GUI thread, forwards
segments to the overlay, and mirrors the CLI's SRT append behavior by reusing
LiveDisplay. `demo=True` feeds scripted segments instead of capturing audio —
lets the UI be developed and verified without any audio or ML dependencies.
"""

from __future__ import annotations

import queue
import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget

from src.app.overlay import CaptionOverlay

DEMO_SEGMENTS: list[str] = [
    "（藤原）あっ みかん 頂きますね",
    "（白銀）かぐや、その話は前も聞いたぞ",
    "（かぐや）ふふっ…では次の問題に参りましょう",
    "今日も平和で、平和すぎる日曜日です",
    "（会長）勝負だ、かぐや！",
]


class OverlayController:
    """Owns the pipeline threads and pumps segments into the overlay."""

    def __init__(
        self,
        overlay: CaptionOverlay,
        model_size: str = "small",
        srt_path: Path | None = None,
        demo: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        self.overlay = overlay
        self.model_size = model_size
        self.demo = demo
        self._srt_path = srt_path

        self._display = None
        self._stream: object | None = None
        self._capture = None
        self._threads: list[threading.Thread] = []
        self._demo_timer: QTimer | None = None
        self._demo_index = 0
        self._previous_text = ""
        self._running = False

        self._poll_timer = QTimer(parent)
        self._poll_timer.setInterval(250)
        self._poll_timer.timeout.connect(self._drain_display_queue)

        self._demo_qtimer: QTimer | None = None

    # ── Lifecycle ────────────────────────────────────────
    def start(self) -> None:
        self._running = True
        self._poll_timer.start()

        if self._srt_path is not None and not self.demo:
            from src.transcription.display import LiveDisplay

            self._display = LiveDisplay(srt_path)

        if self.demo:
            self.overlay.set_status("Demo mode · no audio capture")
            self._start_demo()
            return

        self.overlay.set_status(f"Loading model '{self.model_size}'… (first run downloads it)")

        def load_and_capture() -> None:
            try:
                from src.audio.capture import AudioCapture
                from src.transcription.stream import LiveStream

                self._stream = LiveStream(model_size=self.model_size)
                self._stream.start()  # loads the whisper model (blocking)
                self._capture = AudioCapture()
                self._capture.start(callback=lambda chunk: self._stream.push_audio(chunk))
                self.overlay.set_status(f"Listening · {self.model_size}")
            except Exception as exc:  # surface pipeline failure in the UI
                self.overlay.set_status(f"Error: {exc}")

        thread = threading.Thread(target=load_and_capture, daemon=True)
        self._threads.append(thread)
        thread.start()

    def stop(self) -> None:
        self._running = False
        self._poll_timer.stop()
        if self._demo_qtimer is not None:
            self._demo_qtimer.stop()
        if self._capture is not None:
            self._capture.stop()
        if self._stream is not None:
            self._stream.stop()

    # ── GUI-thread queue drain ───────────────────────────
    def _drain_display_queue(self) -> None:
        if self._stream is None:
            return
        while True:
            try:
                seg = self._stream.display_queue.get_nowait()
            except queue.Empty:
                break
            text = seg.get("text", "").strip()
            if not text:
                continue
            is_error = seg.get("id", 0) < 0
            self.overlay.set_error_style(is_error)
            self.overlay.set_captions(current=text, previous=self._previous_text)
            if not is_error:
                self._previous_text = text
            if self._display is not None:
                self._display.add_segment(seg)

    # ── Demo mode (no audio / no models) ─────────────────
    def _start_demo(self) -> None:
        self._demo_qtimer = QTimer(self._poll_timer.parent())
        self._demo_qtimer.setInterval(2200)

        def next_demo_segment() -> None:
            text = DEMO_SEGMENTS[self._demo_index % len(DEMO_SEGMENTS)]
            self._demo_index += 1
            seg = {
                "id": self._demo_index,
                "start": float(self._demo_index * 2),
                "end": float(self._demo_index * 2 + 2),
                "text": text,
                "language": "ja",
            }
            self._stream = self._stream or _FakeStream(seg)
            self.overlay.set_captions(current=text, previous=self._previous_text)
            self._previous_text = text
            if self._display is not None:
                self._display.add_segment(seg)

        self._stream = self._stream or _FakeStream()
        self._demo_qtimer.timeout.connect(next_demo_segment)
        self._demo_qtimer.start()

    def default_srt_path(self) -> Path:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return Path(f"data/output/live_{timestamp}.srt")


class _FakeStream:
    """Stand-in for LiveStream in demo mode (only the queue is polled)."""

    def __init__(self, *args: object) -> None:
        self.display_queue: queue.Queue[dict] = queue.Queue()
        self.current_rms: float = 0.0

    def stop(self) -> None:
        pass
