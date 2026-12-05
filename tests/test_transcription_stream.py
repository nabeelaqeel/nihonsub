"""Unit tests for src/transcription/stream.py — SpeechBuffer state machine.

Uses a scripted fake VAD — no model downloads. SpeechBuffer is driven
frame-by-frame (synchronously); LiveStream's frame-buffering and queue plumbing
are driven synchronously through _vad_loop by pre-filling vad_queue.
"""

from collections.abc import Sequence
from types import SimpleNamespace

import numpy as np
import pytest
import torch

from src.transcription import stream as stream_mod

FRAME = stream_mod.FRAME_SIZE  # 512
PRE_FRAMES = stream_mod.PRE_BUFFER_FRAMES  # 17


class _Prob:
    """Mimics the single-element tensor silero-vad v6 returns."""

    def __init__(self, value: float) -> None:
        self._value = value

    def item(self) -> float:
        return self._value


class FakeVAD:
    """Scripted silero-vad stand-in: pops one probability per frame."""

    def __init__(self, probs: Sequence[float]) -> None:
        self.probs = list(probs)
        self.calls: list[tuple[tuple[int, ...], object, int]] = []

    def __call__(self, tensor: torch.Tensor, sample_rate: int) -> _Prob:
        self.calls.append((tuple(tensor.shape), tensor.dtype, sample_rate))
        if not self.probs:
            raise AssertionError("FakeVAD ran out of scripted probabilities")
        return _Prob(self.probs.pop(0))


class RecordingVAD:
    """Fake VAD that records received frames and stops the stream after N calls."""

    def __init__(self, probs: Sequence[float], stop_after: int, stream_ref) -> None:
        self.probs = list(probs)
        self.stop_after = stop_after
        self._stream_ref = stream_ref
        self.frames: list[np.ndarray] = []

    def __call__(self, tensor: torch.Tensor, sample_rate: int) -> _Prob:
        self.frames.append(tensor.squeeze(0).numpy())
        if len(self.frames) >= self.stop_after:
            self._stream_ref.running = False
        if not self.probs:
            raise AssertionError("RecordingVAD ran out of scripted probabilities")
        return _Prob(self.probs.pop(0))


def _frame(fill: float, size: int = FRAME) -> np.ndarray:
    return np.full(size, fill, dtype=np.float32)


def _make_stream(monkeypatch: pytest.MonkeyPatch) -> stream_mod.LiveStream:
    """LiveStream without any real model: silero_vad and whisper are never loaded."""
    monkeypatch.setattr(
        stream_mod,
        "silero_vad",
        SimpleNamespace(load_silero_vad=lambda: FakeVAD([0.0])),
    )
    ls = stream_mod.LiveStream()
    ls.running = False
    return ls


class TestVADCallingContract:
    def test_vad_receives_float32_tensor_1x512_at_16khz(self) -> None:
        vad = FakeVAD([0.0])
        sb = stream_mod.SpeechBuffer(vad)
        sb.process_chunk(_frame(0.0))
        shape, dtype, sample_rate = vad.calls[0]
        assert shape == (1, 512)
        assert dtype == torch.float32
        assert sample_rate == 16000


class TestSpeechOnset:
    def test_state_stays_silence_before_10_consecutive_speech_frames(self) -> None:
        sb = stream_mod.SpeechBuffer(FakeVAD([0.9] * 9))
        for _ in range(9):
            assert sb.process_chunk(_frame(0.5)) is None
        assert sb.state == "silence"
        assert sb.audio_buffer.size == 0

    def test_onset_after_10_consecutive_speech_frames(self) -> None:
        sb = stream_mod.SpeechBuffer(FakeVAD([0.9] * 10))
        for _ in range(9):
            sb.process_chunk(_frame(0.5))
        # the onset frame itself must not emit anything
        assert sb.process_chunk(_frame(0.5)) is None
        assert sb.state == "speaking"
        # pre-buffer (all 10 speech frames so far), onset frame counted once
        assert sb.audio_buffer.size == 10 * FRAME

    def test_single_silent_frame_resets_speech_streak(self) -> None:
        sb = stream_mod.SpeechBuffer(FakeVAD([0.9] * 9 + [0.0] + [0.9] * 10))
        for _ in range(10):  # 9 speech + 1 silence
            sb.process_chunk(_frame(0.5))
        assert sb.state == "silence"
        for _ in range(9):  # new streak, still below 10
            sb.process_chunk(_frame(0.5))
        assert sb.state == "silence"
        sb.process_chunk(_frame(0.5))  # 10th consecutive speech frame
        assert sb.state == "speaking"

    def test_prob_equal_to_threshold_counts_as_silence(self) -> None:
        sb = stream_mod.SpeechBuffer(FakeVAD([0.5] * 12))
        for _ in range(12):
            sb.process_chunk(_frame(0.0))
        assert sb.state == "silence"

    def test_custom_threshold(self) -> None:
        sb = stream_mod.SpeechBuffer(FakeVAD([0.7] * 12), threshold=0.8)
        for _ in range(12):
            sb.process_chunk(_frame(0.0))
        assert sb.state == "silence"


class TestPreBuffer:
    def test_pre_buffer_capped_at_17_frames(self) -> None:
        sb = stream_mod.SpeechBuffer(FakeVAD([0.0] * 30))
        for _ in range(30):
            sb.process_chunk(_frame(0.0))
        assert sb.pre_buffer.size == PRE_FRAMES * FRAME

    def test_onset_audio_includes_pre_speech_frames(self) -> None:
        # 20 silent frames, then 10 speech frames; every frame uniquely valued
        n_silence, n_speech = 20, 10
        frames = [_frame(i / 1000) for i in range(n_silence + n_speech)]
        sb = stream_mod.SpeechBuffer(FakeVAD([0.0] * n_silence + [0.9] * n_speech))
        audio_at_onset = None
        for frame in frames:
            sb.process_chunk(frame)
            if sb.state == "speaking" and audio_at_onset is None:
                audio_at_onset = sb.audio_buffer.copy()
        assert audio_at_onset is not None
        expected = np.concatenate(frames[n_silence + n_speech - PRE_FRAMES:])
        np.testing.assert_array_equal(audio_at_onset, expected)


class TestEmission:
    def _speak_then_silence(self) -> tuple[stream_mod.SpeechBuffer, dict | None]:
        n_speech = 15
        sb = stream_mod.SpeechBuffer(FakeVAD([0.9] * n_speech + [0.0] * 20))
        for _ in range(n_speech):
            sb.process_chunk(_frame(0.5))
        for _ in range(19):
            assert sb.process_chunk(_frame(0.0)) is None
        seg = sb.process_chunk(_frame(0.0))  # 20th silent frame emits
        return sb, seg

    def test_emits_after_20_consecutive_silent_frames(self) -> None:
        _, seg = self._speak_then_silence()
        assert seg is not None
        assert set(seg.keys()) == {"audio", "start", "end"}

    def test_emitted_audio_is_float32_with_exact_length(self) -> None:
        _, seg = self._speak_then_silence()
        audio = seg["audio"]
        assert isinstance(audio, np.ndarray)
        assert audio.dtype == np.float32
        # 10 onset frames (pre-buffer) + 5 further speech + 20 trailing silence
        assert audio.size == 35 * FRAME

    def test_state_and_counters_reset_after_emission(self) -> None:
        sb, seg = self._speak_then_silence()
        assert seg is not None
        assert sb.state == "silence"
        assert sb.speech_consecutive == 0
        assert sb.silence_consecutive == 0
        assert sb.audio_buffer.size == 0

    def test_start_and_end_are_wallclock_ordered(self) -> None:
        _, seg = self._speak_then_silence()
        assert isinstance(seg["start"], float)
        assert isinstance(seg["end"], float)
        assert seg["start"] <= seg["end"]

    def test_can_recollect_a_second_segment_after_emission(self) -> None:
        probs = [0.9] * 10 + [0.0] * 20 + [0.9] * 10 + [0.0] * 20
        sb = stream_mod.SpeechBuffer(FakeVAD(probs))
        emissions = []
        for _ in range(60):
            seg = sb.process_chunk(_frame(0.1))
            if seg is not None:
                emissions.append(seg)
        assert len(emissions) == 2
        for seg in emissions:
            assert set(seg.keys()) == {"audio", "start", "end"}


class TestReset:
    def test_reset_clears_all_state(self) -> None:
        sb = stream_mod.SpeechBuffer(FakeVAD([0.9] * 10))
        for _ in range(10):
            sb.process_chunk(_frame(0.5))
        assert sb.state == "speaking"
        sb.reset()
        assert sb.state == "silence"
        assert sb.speech_consecutive == 0
        assert sb.silence_consecutive == 0
        assert sb.audio_buffer.size == 0
        assert sb.pre_buffer.size == 0


class TestVadLoopFrameSlicing:
    def test_arbitrary_chunks_are_sliced_into_exact_512_sample_frames(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        chunk_sizes = [700, 900, 256, 1300]
        total = sum(chunk_sizes)  # 3156
        n_frames, leftover = divmod(total, FRAME)  # 6 frames + 84 samples
        assert (n_frames, leftover) == (6, 84)

        rng = np.random.default_rng(42)
        push_stream = rng.standard_normal(total).astype(np.float32)
        chunks, offset = [], 0
        for size in chunk_sizes:
            chunks.append(push_stream[offset:offset + size])
            offset += size

        ls = _make_stream(monkeypatch)
        vad = RecordingVAD([0.0] * n_frames, stop_after=n_frames, stream_ref=ls)
        ls.vad_model = vad
        for chunk in chunks:
            ls.push_audio(chunk)
        ls.running = True
        ls._vad_loop()  # runs synchronously; RecordingVAD stops it after 6 frames

        assert len(vad.frames) == n_frames
        for i, frame in enumerate(vad.frames):
            np.testing.assert_array_equal(
                frame, push_stream[i * FRAME:(i + 1) * FRAME]
            )
        assert ls.transcribe_queue.qsize() == 0


class TestVadLoopEmission:
    def test_speech_segment_reaches_transcribe_queue(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        n_speech, n_silence = 10, 20
        ls = _make_stream(monkeypatch)
        vad = RecordingVAD(
            [0.9] * n_speech + [0.0] * n_silence,
            stop_after=n_speech + n_silence,
            stream_ref=ls,
        )
        ls.vad_model = vad
        for _ in range(n_speech + n_silence):
            ls.push_audio(_frame(0.1))
        ls.running = True
        ls._vad_loop()

        seg = ls.transcribe_queue.get_nowait()
        assert set(seg.keys()) == {"audio", "start", "end"}
        assert isinstance(seg["audio"], np.ndarray)
        assert ls.transcribe_queue.qsize() == 0


class TestVadLoopError:
    def test_vad_exception_is_reported_to_display_queue(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ls = _make_stream(monkeypatch)

        class ExplodingVAD(FakeVAD):
            def __call__(self, tensor: torch.Tensor, sample_rate: int) -> _Prob:
                ls.running = False  # end the loop after this failure
                raise RuntimeError("boom")

        ls.vad_model = ExplodingVAD([0.9])
        ls.push_audio(_frame(0.0))
        ls.running = True
        ls._vad_loop()

        msg = ls.display_queue.get_nowait()
        assert msg["id"] == -1
        assert "boom" in msg["text"]
        assert "[VAD error" in msg["text"]


class TestLiveStreamBasics:
    def test_push_audio_updates_rms_and_queues_chunk(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ls = _make_stream(monkeypatch)
        ls.push_audio(np.full(512, 0.5, dtype=np.float32))
        assert ls.current_rms == pytest.approx(0.5)
        assert ls.vad_queue.qsize() == 1

    def test_stop_sets_running_false(self, monkeypatch: pytest.MonkeyPatch) -> None:
        ls = _make_stream(monkeypatch)
        ls.running = True
        ls.stop()
        assert ls.running is False
