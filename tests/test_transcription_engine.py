"""Unit tests for src/transcription/engine.py — result mapping and device logic.

Uses a stub WhisperModel; no model downloads.
"""

import numpy as np
import pytest

from src.transcription import engine


class _FakeSegment:
    def __init__(self, start: float, end: float, text: str) -> None:
        self.start = start
        self.end = end
        self.text = text


class _FakeInfo:
    def __init__(self, language: str) -> None:
        self.language = language


class StubWhisperModel:
    def __init__(self, segments: list[_FakeSegment], info: _FakeInfo) -> None:
        self._segments = segments
        self._info = info
        self.calls: list[tuple[object, dict]] = []

    def transcribe(self, audio, **kwargs):
        self.calls.append((audio, kwargs))
        return iter(self._segments), self._info


class TestTranscribe:
    def test_maps_segments_strips_text_and_returns_language(self) -> None:
        model = StubWhisperModel(
            [_FakeSegment(0.0, 1.5, "  こんにちは  "), _FakeSegment(2.0, 3.0, "世界")],
            _FakeInfo("ja"),
        )
        segments, lang = engine.transcribe(model, np.zeros(16, dtype=np.float32))
        assert lang == "ja"
        assert segments == [
            {"start": 0.0, "end": 1.5, "text": "こんにちは"},
            {"start": 2.0, "end": 3.0, "text": "世界"},
        ]

    def test_default_parameters_passed_to_faster_whisper(self) -> None:
        model = StubWhisperModel([], _FakeInfo("ja"))
        engine.transcribe(model, "audio.wav")
        _, kwargs = model.calls[0]
        assert kwargs["language"] == "ja"
        assert kwargs["beam_size"] == 5
        assert kwargs["word_timestamps"] is True
        assert kwargs["vad_filter"] is False

    def test_custom_language_and_beam(self) -> None:
        model = StubWhisperModel([], _FakeInfo("en"))
        engine.transcribe(model, "audio.wav", language="en", beam_size=1)
        _, kwargs = model.calls[0]
        assert kwargs["language"] == "en"
        assert kwargs["beam_size"] == 1

    def test_no_segments_yields_empty_list(self) -> None:
        model = StubWhisperModel([], _FakeInfo("ja"))
        segments, lang = engine.transcribe(model, "x.wav")
        assert segments == []
        assert lang == "ja"


class TestTranscribeSegments:
    def test_joins_segment_texts_with_space(self) -> None:
        model = StubWhisperModel(
            [_FakeSegment(0.0, 1.0, "あ"), _FakeSegment(1.0, 2.0, "い")],
            _FakeInfo("ja"),
        )
        segs = [{"start": 0.0, "end": 2.0, "audio_path": "a.wav"}]
        out = engine.transcribe_segments(model, segs)
        assert out[0]["text"] == "あ い"
        assert model.calls[0][0] == "a.wav"

    def test_no_whisper_segments_gives_empty_text(self) -> None:
        model = StubWhisperModel([], _FakeInfo("ja"))
        segs = [{"start": 0.0, "end": 2.0, "audio_path": "a.wav"}]
        out = engine.transcribe_segments(model, segs)
        assert out[0]["text"] == ""


class TestLoadModelDeviceSelection:
    def _patch_whisper(self, monkeypatch: pytest.MonkeyPatch, rec: dict) -> None:
        class FakeWhisperModel:
            def __init__(self, size, device, compute_type) -> None:
                rec.update(size=size, device=device, compute_type=compute_type)

        monkeypatch.setattr(engine, "WhisperModel", FakeWhisperModel)

    def test_auto_picks_cpu_without_cuda(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import torch
        monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
        rec: dict = {}
        self._patch_whisper(monkeypatch, rec)
        engine.load_model("small", device="auto")
        assert rec == {"size": "small", "device": "cpu", "compute_type": "int8"}

    def test_auto_picks_cuda_with_float16(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import torch
        monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
        rec: dict = {}
        self._patch_whisper(monkeypatch, rec)
        engine.load_model("small", device="auto")
        assert rec["device"] == "cuda"
        assert rec["compute_type"] == "float16"

    def test_explicit_cpu_uses_int8(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rec: dict = {}
        self._patch_whisper(monkeypatch, rec)
        engine.load_model("medium", device="cpu")
        assert rec["device"] == "cpu"
        assert rec["compute_type"] == "int8"

    def test_model_size_passed_through(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rec: dict = {}
        self._patch_whisper(monkeypatch, rec)
        engine.load_model("large-v3", device="cpu")
        assert rec["size"] == "large-v3"
