"""Unit tests for src/config.py — Settings defaults and env/.env overrides."""

from pathlib import Path

import pytest

from src.config import Settings, settings

ENV_NAMES = [
    "WHISPER_MODEL_SIZE",
    "WHISPER_DEVICE",
    "WHISPER_INITIAL_PROMPT",
    "SUBTITLE_FORMAT",
    "VAD_THRESHOLD",
    "VAD_MIN_SPEECH_DURATION_MS",
    "VAD_MIN_SILENCE_DURATION_MS",
]


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No relevant env vars and no .env file — pure defaults."""
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)  # tmp_path has no .env


class TestDefaults:
    def test_documented_defaults(self, clean_env: None) -> None:
        s = Settings()
        assert s.whisper_model_size == "medium"
        assert s.whisper_device == "auto"
        assert s.whisper_initial_prompt is None
        assert s.subtitle_format == "srt"
        assert s.vad_threshold == 0.5
        assert s.vad_min_speech_duration_ms == 250
        assert s.vad_min_silence_duration_ms == 500

    def test_unknown_env_vars_are_ignored(
        self, clean_env: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("SOME_UNRELATED_VAR", "whatever")
        s = Settings()
        assert s.whisper_model_size == "medium"


class TestEnvOverride:
    def test_env_vars_override_defaults(
        self, clean_env: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("WHISPER_MODEL_SIZE", "small")
        monkeypatch.setenv("WHISPER_DEVICE", "cpu")
        monkeypatch.setenv("WHISPER_INITIAL_PROMPT", "以下は日本語のアニメです。")
        monkeypatch.setenv("SUBTITLE_FORMAT", "vtt")
        monkeypatch.setenv("VAD_THRESHOLD", "0.7")
        monkeypatch.setenv("VAD_MIN_SPEECH_DURATION_MS", "100")
        monkeypatch.setenv("VAD_MIN_SILENCE_DURATION_MS", "700")
        s = Settings()
        assert s.whisper_model_size == "small"
        assert s.whisper_device == "cpu"
        assert s.whisper_initial_prompt == "以下は日本語のアニメです。"
        assert s.subtitle_format == "vtt"
        assert s.vad_threshold == 0.7
        assert s.vad_min_speech_duration_ms == 100
        assert s.vad_min_silence_duration_ms == 700

    def test_dotenv_file_is_honored(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        for name in ENV_NAMES:
            monkeypatch.delenv(name, raising=False)
        (tmp_path / ".env").write_text(
            "WHISPER_MODEL_SIZE=base\nSUBTITLE_FORMAT=vtt\n", encoding="utf-8"
        )
        monkeypatch.chdir(tmp_path)
        s = Settings()
        assert s.whisper_model_size == "base"
        assert s.subtitle_format == "vtt"
        assert s.vad_threshold == 0.5  # untouched values keep defaults

    def test_env_beats_dotenv(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        for name in ENV_NAMES:
            monkeypatch.delenv(name, raising=False)
        (tmp_path / ".env").write_text("WHISPER_MODEL_SIZE=base\n", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("WHISPER_MODEL_SIZE", "tiny")
        assert Settings().whisper_model_size == "tiny"


class TestModuleSettings:
    def test_module_exports_settings_instance(self) -> None:
        assert isinstance(settings, Settings)
