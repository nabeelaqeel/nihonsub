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


# ── transcribe_sliced (VAD-sliced transcription) ────────────

SR = engine.SAMPLE_RATE  # 16000


class _SlicedStubModel:
    """Records every transcribe() call; scripted segments per call index."""

    def __init__(
        self,
        per_call_segments: list[list[_FakeSegment]] | None = None,
        info: _FakeInfo | None = None,
    ) -> None:
        self._per_call = per_call_segments
        self._info = info or _FakeInfo("ja")
        self.calls: list[tuple[np.ndarray, dict]] = []

    def transcribe(self, audio, **kwargs):
        self.calls.append((np.asarray(audio), kwargs))
        idx = len(self.calls) - 1
        segs = (
            self._per_call[idx]
            if self._per_call and idx < len(self._per_call)
            else []
        )
        return iter(list(segs)), self._info


class TestTranscribeSliced:
    """2.0 s of fake 16 kHz audio, sliced on scripted VAD segments."""

    fake_audio = np.arange(32000, dtype=np.float32)

    @pytest.fixture
    def decode_record(self, monkeypatch: pytest.MonkeyPatch) -> dict:
        """Stub engine.decode_audio; records the call, returns fake audio."""
        rec: dict = {}

        def fake_decode(path, sampling_rate=16000):
            rec["path"] = path
            rec["sampling_rate"] = sampling_rate
            return self.fake_audio

        monkeypatch.setattr(engine, "decode_audio", fake_decode)
        return rec

    def test_decode_audio_called_once_at_16khz(
        self, decode_record: dict
    ) -> None:
        model = _SlicedStubModel()
        engine.transcribe_sliced(model, "ep.wav", [{"start": 0.0, "end": 1.0}])
        assert decode_record["path"] == "ep.wav"
        assert decode_record["sampling_rate"] == SR

    def test_slices_are_padded_and_clamped_to_audio_bounds(
        self, decode_record: dict
    ) -> None:
        # 0.2 s pad = 3200 samples; slice 1 clamps start at 0,
        # slice 2 clamps end at 32000 (audio length).
        # merge_gap_s=0.0 disables merging so the two segments stay separate.
        segs = [{"start": 0.0, "end": 1.0}, {"start": 1.5, "end": 2.0}]
        model = _SlicedStubModel()
        engine.transcribe_sliced(model, "ep.wav", segs, merge_gap_s=0.0)
        assert len(model.calls) == 2
        np.testing.assert_array_equal(model.calls[0][0], self.fake_audio[0:19200])
        np.testing.assert_array_equal(model.calls[1][0], self.fake_audio[20800:32000])

    def test_segment_times_offset_by_slice_start(self, decode_record: dict) -> None:
        # Slice 2 starts at 20800 samples -> offset 20800/16000 = 1.3 s.
        model = _SlicedStubModel(per_call_segments=[
            [_FakeSegment(0.0, 1.0, "あ")],
            [_FakeSegment(0.0, 0.5, "い")],
        ])
        results, _ = engine.transcribe_sliced(
            model, "ep.wav",
            [{"start": 0.0, "end": 1.0}, {"start": 1.5, "end": 2.0}],
            merge_gap_s=0.0,
        )
        assert results[0]["start"] == pytest.approx(0.0)
        assert results[0]["end"] == pytest.approx(1.0)
        assert results[1]["start"] == pytest.approx(1.3)
        assert results[1]["end"] == pytest.approx(1.8)

    def test_offsets_account_for_pad_clamping(self, decode_record: dict) -> None:
        # Segment at t=0.1: slice starts at max(0, 1600-3200)=0 -> offset 0.0,
        # even though the slice includes 0.1 s of pre-speech pad.
        model = _SlicedStubModel(per_call_segments=[
            [_FakeSegment(0.2, 0.9, "う")],
        ])
        results, _ = engine.transcribe_sliced(
            model, "ep.wav", [{"start": 0.1, "end": 1.0}]
        )
        assert results[0]["start"] == pytest.approx(0.2)
        assert results[0]["end"] == pytest.approx(0.9)

    def test_skips_slices_shorter_than_min_length(
        self, decode_record: dict
    ) -> None:
        # 0.1 s = 1600 samples < 0.2 s minimum -> no Whisper call at all.
        model = _SlicedStubModel()
        results, lang = engine.transcribe_sliced(
            model, "ep.wav", [{"start": 0.0, "end": 0.1}]
        )
        assert model.calls == []
        assert results == []
        assert lang == "ja"

    def test_skips_empty_text_segments(self, decode_record: dict) -> None:
        model = _SlicedStubModel(per_call_segments=[
            [_FakeSegment(0.0, 0.5, "   "), _FakeSegment(0.5, 1.0, "え")],
        ])
        results, _ = engine.transcribe_sliced(model, "ep.wav",
                                              [{"start": 0.0, "end": 1.0}])
        assert results == [{"start": 0.5, "end": 1.0, "text": "え"}]

    def test_whisper_call_kwargs(self, decode_record: dict) -> None:
        model = _SlicedStubModel()
        engine.transcribe_sliced(model, "ep.wav", [{"start": 0.0, "end": 1.0}])
        kwargs = model.calls[0][1]
        assert kwargs["language"] == "ja"
        assert kwargs["beam_size"] == 5
        assert kwargs["word_timestamps"] is True
        assert kwargs["initial_prompt"] is None

    def test_initial_prompt_passed_through(self, decode_record: dict) -> None:
        prompt = "以下は日本語のアニメの会話です。"
        model = _SlicedStubModel()
        engine.transcribe_sliced(model, "ep.wav", [{"start": 0.0, "end": 1.0}],
                                 initial_prompt=prompt)
        assert model.calls[0][1]["initial_prompt"] == prompt

    def test_custom_language_and_beam(self, decode_record: dict) -> None:
        model = _SlicedStubModel()
        engine.transcribe_sliced(model, "ep.wav", [{"start": 0.0, "end": 1.0}],
                                 language="en", beam_size=1)
        kwargs = model.calls[0][1]
        assert kwargs["language"] == "en"
        assert kwargs["beam_size"] == 1

    def test_detected_language_from_first_slice(self, decode_record: dict) -> None:
        model = _SlicedStubModel(info=_FakeInfo("en"))
        _, lang = engine.transcribe_sliced(model, "ep.wav",
                                           [{"start": 0.0, "end": 1.0}])
        assert lang == "en"

    def test_no_speech_segments_runs_no_calls(self, decode_record: dict) -> None:
        model = _SlicedStubModel()
        results, lang = engine.transcribe_sliced(model, "ep.wav", [])
        assert results == []
        assert lang == "ja"
        assert model.calls == []

    def test_real_decode_audio_imported_from_faster_whisper(self) -> None:
        # Contract: the real decode helper is used (verified compatible
        # with faster-whisper 1.2.1 / av 14.x).
        from faster_whisper.audio import decode_audio
        assert engine.decode_audio is decode_audio

    def test_real_decode_audio_slices_a_synthetic_wav(
        self, tmp_path
    ) -> None:
        # End-to-end over the real PyAV decode path (no model download):
        # 2 s synthetic wav, one 1 s speech segment + 0.2 s pad, start clamped.
        import soundfile as sf

        data = np.sin(np.linspace(0.0, 100.0, SR * 2)).astype(np.float32)
        wav = tmp_path / "ep.wav"
        sf.write(str(wav), data, SR, subtype="PCM_16")

        model = _SlicedStubModel()
        engine.transcribe_sliced(model, str(wav), [{"start": 0.0, "end": 1.0}])

        assert len(model.calls) == 1
        assert len(model.calls[0][0]) == int(1.2 * SR)  # 1.0 s + 0.2 s pad

    def test_sliced_call_count_reduced_by_merging(
        self, decode_record: dict
    ) -> None:
        # Two segments 0.3 s apart merge under the default 1.0 s gap ->
        # one Whisper call instead of two (context restoration).
        segs = [{"start": 0.0, "end": 1.0}, {"start": 1.3, "end": 2.0}]
        model = _SlicedStubModel()
        engine.transcribe_sliced(model, "ep.wav", segs)
        assert len(model.calls) == 1


class TestMergeCloseSegments:
    def test_merges_within_gap(self) -> None:
        segs = [{"start": 0.0, "end": 1.0}, {"start": 1.3, "end": 2.0}]
        out = engine.merge_close_segments(segs, max_gap_s=1.0)
        assert out == [{"start": 0.0, "end": 2.0}]

    def test_keeps_segments_far_apart(self) -> None:
        segs = [{"start": 0.0, "end": 1.0}, {"start": 5.0, "end": 6.0}]
        assert engine.merge_close_segments(segs, max_gap_s=1.0) == segs

    def test_transitive_merge_chain(self) -> None:
        segs = [
            {"start": 0.0, "end": 1.0},
            {"start": 1.5, "end": 2.0},
            {"start": 2.4, "end": 3.0},
        ]
        out = engine.merge_close_segments(segs, max_gap_s=1.0)
        assert out == [{"start": 0.0, "end": 3.0}]

    def test_sorts_unsorted_input(self) -> None:
        segs = [{"start": 5.0, "end": 6.0}, {"start": 0.0, "end": 1.0}]
        out = engine.merge_close_segments(segs, max_gap_s=1.0)
        assert out == [{"start": 0.0, "end": 1.0}, {"start": 5.0, "end": 6.0}]

    def test_gap_equal_to_max_merges(self) -> None:
        segs = [{"start": 0.0, "end": 1.0}, {"start": 2.0, "end": 3.0}]
        out = engine.merge_close_segments(segs, max_gap_s=1.0)
        assert out == [{"start": 0.0, "end": 3.0}]
