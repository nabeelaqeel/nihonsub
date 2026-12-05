"""Unit tests for src/transcription/display.py — live SRT append and timestamps."""

from pathlib import Path

import pytest
from rich.layout import Layout

from src.transcription.display import LiveDisplay


def _seg(seg_id: int, start: float, end: float, text: str) -> dict:
    return {"id": seg_id, "start": start, "end": end, "text": text}


class TestFormatSrtTimestamp:
    @pytest.mark.parametrize("seconds,expected", [
        (0.0, "00:00:00,000"),
        (1.5, "00:00:01,500"),
        (59.999, "00:00:59,999"),
        (125.25, "00:02:05,250"),
        (3661.25, "01:01:01,250"),
    ])
    def test_formats_srt_timestamps(self, seconds: float, expected: str) -> None:
        display = LiveDisplay()
        assert display._format_srt_timestamp(seconds) == expected


class TestInit:
    def test_existing_srt_is_truncated_at_session_start(
        self, tmp_path: Path
    ) -> None:
        srt = tmp_path / "live.srt"
        srt.write_text("stale content\n", encoding="utf-8")
        LiveDisplay(srt)
        assert srt.read_text(encoding="utf-8") == ""

    def test_creates_parent_directories(self, tmp_path: Path) -> None:
        srt = tmp_path / "deep" / "nested" / "live.srt"
        LiveDisplay(srt)
        assert srt.exists()

    def test_without_srt_path_no_file_is_touched(self, tmp_path: Path) -> None:
        LiveDisplay()
        assert list(tmp_path.iterdir()) == []


class TestAppendSrt:
    def test_session_relative_timestamps(self, tmp_path: Path) -> None:
        srt = tmp_path / "live.srt"
        display = LiveDisplay(srt)
        base = display.session_start
        display.add_segment(_seg(1, base + 1.5, base + 2.75, "こんにちは"))
        content = srt.read_text(encoding="utf-8")
        assert content == "1\n00:00:01,500 --> 00:00:02,750\nこんにちは\n\n"

    def test_appends_grow_the_file(self, tmp_path: Path) -> None:
        srt = tmp_path / "live.srt"
        display = LiveDisplay(srt)
        base = display.session_start
        display.add_segment(_seg(1, base + 0.0, base + 1.0, "一つ目"))
        first = srt.read_text(encoding="utf-8")
        display.add_segment(_seg(2, base + 2.0, base + 3.0, "二つ目"))
        second = srt.read_text(encoding="utf-8")
        assert second.startswith(first)
        assert second.count("-->") == 2
        assert second.split("\n")[4] == "2"
        assert second.endswith("二つ目\n\n")

    def test_negative_id_is_skipped_in_file(self, tmp_path: Path) -> None:
        srt = tmp_path / "live.srt"
        display = LiveDisplay(srt)
        base = display.session_start
        display.add_segment(_seg(-1, base, base + 1.0, "[VAD error: boom]"))
        assert srt.read_text(encoding="utf-8") == ""

    def test_empty_text_is_skipped_in_file(self, tmp_path: Path) -> None:
        srt = tmp_path / "live.srt"
        display = LiveDisplay(srt)
        base = display.session_start
        display.add_segment(_seg(1, base, base + 1.0, "   "))
        assert srt.read_text(encoding="utf-8") == ""

    def test_error_placeholder_does_not_break_sequential_indices(
        self, tmp_path: Path
    ) -> None:
        srt = tmp_path / "live.srt"
        display = LiveDisplay(srt)
        base = display.session_start
        display.add_segment(_seg(-1, base, base + 1.0, "[VAD error: boom]"))
        display.add_segment(_seg(1, base + 2.0, base + 3.0, "こんにちは"))
        display.add_segment(_seg(2, base + 4.0, base + 5.0, "世界"))
        lines = srt.read_text(encoding="utf-8").split("\n")
        assert len(display.segments) == 3  # placeholder still recorded
        assert lines[0] == "1"
        assert lines[4] == "2"

    def test_text_is_stripped(self, tmp_path: Path) -> None:
        srt = tmp_path / "live.srt"
        display = LiveDisplay(srt)
        base = display.session_start
        display.add_segment(_seg(1, base, base + 1.0, "  テスト  "))
        assert "  テスト  " not in srt.read_text(encoding="utf-8")
        assert "テスト" in srt.read_text(encoding="utf-8")


class TestAddSegmentWithoutFile:
    def test_segments_recorded_without_srt_path(self) -> None:
        display = LiveDisplay()
        base = display.session_start
        display.add_segment(_seg(1, base, base + 1.0, "テスト"))
        assert len(display.segments) == 1


class TestRender:
    def test_render_returns_layout(self) -> None:
        display = LiveDisplay()
        base = display.session_start
        display.add_segment(_seg(1, base, base + 1.0, "テスト"))
        assert isinstance(display.render(), Layout)

    def test_render_with_many_segments_does_not_crash(self) -> None:
        display = LiveDisplay()
        base = display.session_start
        for i in range(30):
            display.add_segment(_seg(i + 1, base + i, base + i + 1.0, f"せぐ{i}"))
        assert isinstance(display.render(), Layout)


class TestFinalSummary:
    def test_summary_mentions_counts(self, tmp_path: Path) -> None:
        display = LiveDisplay(tmp_path / "live.srt")
        base = display.session_start
        display.add_segment(_seg(1, base, base + 1.0, "テスト"))
        with display.console.capture() as captured:
            display.final_summary()
        out = captured.get()
        assert "Session Summary" in out
        assert "Segments: 1" in out
