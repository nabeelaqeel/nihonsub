"""Unit tests for src/subtitle/generator.py — SRT/VTT formatting and file writing."""

from pathlib import Path

import pytest

from src.subtitle.generator import (
    format_timestamp,
    generate_srt,
    generate_vtt,
    write_subtitles,
)


def _seg(start: float, end: float, text: str) -> dict:
    return {"start": start, "end": end, "text": text}


class TestFormatTimestamp:
    def test_srt_uses_comma(self) -> None:
        assert format_timestamp(0.0, "srt") == "00:00:00,000"

    def test_vtt_uses_dot(self) -> None:
        assert format_timestamp(0.0, "vtt") == "00:00:00.000"

    def test_over_one_hour(self) -> None:
        assert format_timestamp(3661.5, "srt") == "01:01:01,500"
        assert format_timestamp(3661.5, "vtt") == "01:01:01.500"

    def test_minutes_only(self) -> None:
        assert format_timestamp(125.25, "srt") == "00:02:05,250"

    def test_millisecond_rollover_is_nearest(self) -> None:
        # 8.3 s is not exactly representable in binary floating point;
        # the millisecond field must round to 300, not truncate to 299.
        assert format_timestamp(8.3, "srt") == "00:00:08,300"

    def test_unsupported_format_raises(self) -> None:
        with pytest.raises(ValueError, match="Unsupported format"):
            format_timestamp(1.0, "ass")


class TestGenerateSrt:
    def test_single_segment_block_shape(self) -> None:
        out = generate_srt([_seg(1.0, 2.5, "こんにちは")])
        assert out == "1\n00:00:01,000 --> 00:00:02,500\nこんにちは\n"

    def test_no_header_line(self) -> None:
        out = generate_srt([_seg(0.0, 1.0, "あ")])
        assert not out.startswith("WEBVTT")

    def test_multiple_segments_use_sequential_indices(self) -> None:
        out = generate_srt([_seg(0.0, 1.0, "一"), _seg(2.0, 3.0, "二")])
        lines = out.split("\n")
        assert lines[0] == "1"
        assert lines[4] == "2"

    def test_skipped_segment_does_not_consume_cue_index(self) -> None:
        segs = [_seg(0.0, 1.0, "   "), _seg(2.0, 3.0, "こんにちは")]
        out = generate_srt(segs)
        # only one cue is emitted; it must be numbered 1
        assert out.split("\n")[0] == "1"

    def test_text_is_stripped(self) -> None:
        out = generate_srt([_seg(0.0, 1.0, "  テスト  ")])
        assert "  テスト  " not in out
        assert "テスト" in out

    def test_all_empty_segments_yield_empty_string(self) -> None:
        assert generate_srt([_seg(0.0, 1.0, ""), _seg(2.0, 3.0, "  ")]) == ""

    def test_japanese_text_survives_round_trip(self) -> None:
        out = generate_srt([_seg(0.0, 1.0, "日本語の字幕")])
        assert "日本語の字幕" in out


class TestGenerateVtt:
    def test_starts_with_webvtt_header(self) -> None:
        out = generate_vtt([_seg(0.0, 1.0, "あ")])
        assert out.startswith("WEBVTT\n")

    def test_block_uses_dot_timestamps(self) -> None:
        out = generate_vtt([_seg(1.0, 2.5, "こんにちは")])
        assert "00:00:01.000 --> 00:00:02.500" in out

    def test_sequential_indices(self) -> None:
        out = generate_vtt([_seg(0.0, 1.0, "一"), _seg(2.0, 3.0, "二")])
        lines = out.split("\n")
        assert lines[2] == "1"
        assert lines[6] == "2"

    def test_skipped_segment_does_not_consume_cue_index(self) -> None:
        segs = [_seg(0.0, 1.0, ""), _seg(2.0, 3.0, "こんにちは")]
        out = generate_vtt(segs)
        assert out.split("\n")[2] == "1"

    def test_empty_text_skipped(self) -> None:
        out = generate_vtt([_seg(0.0, 1.0, " ")])
        assert out == "WEBVTT\n"


class TestWriteSubtitles:
    def test_writes_srt_and_returns_path(self, tmp_path: Path) -> None:
        target = tmp_path / "out.srt"
        result = write_subtitles([_seg(0.0, 1.0, "あ")], target, "srt")
        assert result == target
        assert result.exists()
        assert result.read_text(encoding="utf-8") == generate_srt(
            [_seg(0.0, 1.0, "あ")]
        )

    def test_suffix_corrected_to_fmt(self, tmp_path: Path) -> None:
        result = write_subtitles(
            [_seg(0.0, 1.0, "あ")], tmp_path / "episode1.mp4", "srt"
        )
        assert result.name == "episode1.srt"
        assert result.exists()
        assert not (tmp_path / "episode1.mp4").exists()

    def test_matching_suffix_untouched(self, tmp_path: Path) -> None:
        result = write_subtitles(
            [_seg(0.0, 1.0, "あ")], tmp_path / "out.vtt", "vtt"
        )
        assert result.name == "out.vtt"
        assert result.read_text(encoding="utf-8").startswith("WEBVTT")

    def test_wrong_suffix_corrected_to_vtt(self, tmp_path: Path) -> None:
        result = write_subtitles(
            [_seg(0.0, 1.0, "あ")], tmp_path / "out.mp4", "vtt"
        )
        assert result.name == "out.vtt"

    def test_accepts_string_path(self, tmp_path: Path) -> None:
        result = write_subtitles([_seg(0.0, 1.0, "あ")], str(tmp_path / "s.srt"), "srt")
        assert isinstance(result, Path)
        assert result.exists()

    def test_writes_utf8(self, tmp_path: Path) -> None:
        result = write_subtitles([_seg(0.0, 1.0, "日本語")], tmp_path / "j.srt", "srt")
        raw = result.read_bytes()
        assert "日本語".encode("utf-8") in raw

    def test_unsupported_format_raises_before_write(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="Unsupported format"):
            write_subtitles([_seg(0.0, 1.0, "あ")], tmp_path / "x.ass", "ass")
        assert list(tmp_path.iterdir()) == []

    def test_empty_segments_write_empty_file(self, tmp_path: Path) -> None:
        result = write_subtitles([], tmp_path / "empty.srt", "srt")
        assert result.read_text(encoding="utf-8") == ""
