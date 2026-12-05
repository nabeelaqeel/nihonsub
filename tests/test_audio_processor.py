"""Unit tests for src/audio/processor.py — _load_audio with synthetic wav files.

No model downloads: get_speech_timestamps is exercised against a stubbed
silero_vad module.
"""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf
import torch

from src.audio import processor


def _write_wav(path: Path, data: np.ndarray, sr: int) -> Path:
    """Write a float32 wav so sample values are not quantized to PCM16."""
    sf.write(str(path), data, sr, subtype="FLOAT")
    return path


class TestLoadAudioMono:
    def test_returns_float32_tensor_with_leading_channel_axis(
        self, tmp_path: Path
    ) -> None:
        data = np.linspace(-1.0, 1.0, 100, dtype=np.float32)
        wav_path = _write_wav(tmp_path / "mono.wav", data, 16000)
        out = processor._load_audio(wav_path)
        assert isinstance(out, torch.Tensor)
        assert out.dtype == torch.float32
        assert out.shape == (1, 100)

    def test_values_preserved_when_already_16k(self, tmp_path: Path) -> None:
        data = np.array([0.0, 0.5, -0.25, 0.75], dtype=np.float32)
        wav_path = _write_wav(tmp_path / "mono.wav", data, 16000)
        out = processor._load_audio(wav_path)
        np.testing.assert_allclose(out.squeeze(0).numpy(), data, atol=1e-6)


class TestLoadAudioStereo:
    def test_stereo_downmixed_by_channel_mean(self, tmp_path: Path) -> None:
        left = np.full(50, 1.0, dtype=np.float32)
        right = np.full(50, 0.0, dtype=np.float32)
        data = np.stack([left, right], axis=1)  # (50, 2)
        wav_path = _write_wav(tmp_path / "stereo.wav", data, 16000)
        out = processor._load_audio(wav_path)
        assert out.shape == (1, 50)
        np.testing.assert_allclose(
            out.squeeze(0).numpy(), np.full(50, 0.5, dtype=np.float32), atol=1e-6
        )


class TestLoadAudioResample:
    def test_8k_to_16k_doubles_length(self, tmp_path: Path) -> None:
        data = np.zeros(100, dtype=np.float32)
        wav_path = _write_wav(tmp_path / "low.wav", data, 8000)
        out = processor._load_audio(wav_path)
        assert out.shape == (1, 200)
        assert out.dtype == torch.float32

    def test_resampled_signal_matches_interpolated_original(
        self, tmp_path: Path
    ) -> None:
        data = np.sin(np.linspace(0.0, 4 * np.pi, 100)).astype(np.float32)
        wav_path = _write_wav(tmp_path / "low.wav", data, 8000)
        out = processor._load_audio(wav_path).squeeze(0).numpy()
        # endpoints land exactly on original samples
        assert out[0] == pytest.approx(data[0], abs=1e-5)
        assert out[-1] == pytest.approx(data[-1], abs=1e-5)
        # bounded by the original signal (linear interpolation property)
        assert out.min() >= data.min() - 1e-6
        assert out.max() <= data.max() + 1e-6

    def test_44k_to_16k_length_ratio(self, tmp_path: Path) -> None:
        # 4410 samples @ 44100 Hz == exactly 0.1 s -> 1600 samples @ 16 kHz
        data = np.zeros(4410, dtype=np.float32)
        wav_path = _write_wav(tmp_path / "cd.wav", data, 44100)
        out = processor._load_audio(wav_path)
        assert out.shape == (1, 1600)


class _StubSilero:
    """Stands in for the silero_vad module inside processor.get_speech_timestamps."""

    def __init__(self) -> None:
        self.captured: dict = {}
        self.result: list[dict] = [{"start": 0.5, "end": 1.2}]

    def get_speech_timestamps(self, wav, vad, **kwargs):
        self.captured = {
            "wav_shape": tuple(wav.shape),
            "vad": vad,
            **kwargs,
        }
        return self.result


class TestGetSpeechTimestamps:
    def test_passes_seconds_and_defaults_to_silero(self, tmp_path: Path) -> None:
        stub = _StubSilero()
        monkey_vad = object()  # sentinel "model"
        wav_path = _write_wav(tmp_path / "a.wav", np.zeros(16000, np.float32), 16000)
        original = processor.silero_vad
        processor.silero_vad = stub
        try:
            out = processor.get_speech_timestamps(wav_path, monkey_vad)
        finally:
            processor.silero_vad = original
        assert out == [{"start": 0.5, "end": 1.2}]
        assert stub.captured["wav_shape"] == (1, 16000)
        assert stub.captured["vad"] is monkey_vad
        assert stub.captured["threshold"] == 0.5
        assert stub.captured["min_speech_duration_ms"] == 250
        assert stub.captured["min_silence_duration_ms"] == 500
        assert stub.captured["return_seconds"] is True

    def test_custom_threshold_forwarded(self, tmp_path: Path) -> None:
        stub = _StubSilero()
        wav_path = _write_wav(tmp_path / "a.wav", np.zeros(16000, np.float32), 16000)
        original = processor.silero_vad
        processor.silero_vad = stub
        try:
            processor.get_speech_timestamps(
                wav_path, object(), threshold=0.8,
                min_speech_duration_ms=100, min_silence_duration_ms=300,
            )
        finally:
            processor.silero_vad = original
        assert stub.captured["threshold"] == 0.8
        assert stub.captured["min_speech_duration_ms"] == 100
        assert stub.captured["min_silence_duration_ms"] == 300


class TestSplitAudioOnSpeechSegments:
    def test_passthrough_with_audio_path(self, tmp_path: Path) -> None:
        wav_path = tmp_path / "a.wav"
        segments = [{"start": 0.0, "end": 1.0}, {"start": 2.0, "end": 3.0}]
        out = processor.split_audio_on_speech_segments(wav_path, segments)
        assert out == [
            {"start": 0.0, "end": 1.0, "audio_path": str(wav_path)},
            {"start": 2.0, "end": 3.0, "audio_path": str(wav_path)},
        ]
