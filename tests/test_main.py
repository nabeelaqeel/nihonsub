"""Unit tests for src/__main__.py — transcribe_command with a stubbed pipeline.

No ffmpeg, no models: the whole file-mode pipeline is monkeypatched.
"""

from pathlib import Path

import pytest

import src.__main__ as cli


@pytest.fixture
def stub_pipeline(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict:
    """Stub every pipeline step; records what each received."""
    calls: dict = {}

    def fake_extract(input_file, temp_wav):
        temp_wav.write_bytes(b"RIFF")  # simulate extraction creating the temp file
        calls["extract"] = (Path(input_file), Path(temp_wav))
        return temp_wav

    def fake_duration(audio_path: Path) -> float:
        return 12.5

    def fake_load_vad() -> object:
        return object()

    def fake_gst(path, vad_model, **kwargs):
        calls["vad_kwargs"] = kwargs
        return [{"start": 0.0, "end": 1.0}]

    def fake_load_model(size, device="auto"):
        model_obj = object()
        calls["model"] = (size, device)
        calls["model_obj"] = model_obj
        return model_obj

    def fake_transcribe_sliced(model, audio_path, speech_segments,
                               initial_prompt=None, **kwargs):
        calls["transcribe"] = {
            "model": model,
            "audio_path": audio_path,
            "speech_segments": speech_segments,
            "initial_prompt": initial_prompt,
            "kwargs": kwargs,
        }
        return [{"start": 0.0, "end": 1.0, "text": "テスト"}], "ja"

    def fake_write(segments, output_path, fmt):
        calls["write"] = (list(segments), Path(output_path), fmt)
        return Path(output_path)

    monkeypatch.setattr(cli, "extract_audio", fake_extract)
    monkeypatch.setattr(cli, "get_audio_duration", fake_duration)
    monkeypatch.setattr(cli, "load_vad_model", fake_load_vad)
    monkeypatch.setattr(cli, "get_speech_timestamps", fake_gst)
    monkeypatch.setattr(cli, "load_model", fake_load_model)
    monkeypatch.setattr(cli, "transcribe_sliced", fake_transcribe_sliced)
    monkeypatch.setattr(cli, "write_subtitles", fake_write)
    return calls


def _touch_input(tmp_path: Path) -> Path:
    input_file = tmp_path / "episode1.mp4"
    input_file.write_bytes(b"fake video")
    return input_file


class TestInputNotFound:
    def test_missing_input_prints_error_and_runs_nothing(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture,
        tmp_path: Path,
    ) -> None:
        def boom(*args, **kwargs):
            raise AssertionError("pipeline must not run for a missing input")

        monkeypatch.setattr(cli, "extract_audio", boom)
        missing = tmp_path / "nope.mp4"
        cli.transcribe_command(str(missing))
        out = capsys.readouterr().out
        assert "not found" in out
        assert "nope.mp4" in out

    def test_missing_input_writes_no_output(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        cli.transcribe_command(str(tmp_path / "nope.mp4"))
        assert list(tmp_path.iterdir()) == []


class TestDefaultOutputNaming:
    def test_default_output_is_input_with_srt_suffix(
        self, tmp_path: Path, stub_pipeline: dict
    ) -> None:
        input_file = _touch_input(tmp_path)
        cli.transcribe_command(str(input_file), model_size="small",
                               subtitle_format="srt")
        _, out_path, fmt = stub_pipeline["write"]
        assert out_path == tmp_path / "episode1.srt"
        assert fmt == "srt"

    def test_default_output_with_vtt_format(
        self, tmp_path: Path, stub_pipeline: dict
    ) -> None:
        input_file = _touch_input(tmp_path)
        cli.transcribe_command(str(input_file), model_size="small",
                               subtitle_format="vtt")
        _, out_path, fmt = stub_pipeline["write"]
        assert out_path == tmp_path / "episode1.vtt"
        assert fmt == "vtt"

    def test_explicit_output_is_respected(
        self, tmp_path: Path, stub_pipeline: dict
    ) -> None:
        input_file = _touch_input(tmp_path)
        out = tmp_path / "custom" / "out"
        cli.transcribe_command(str(input_file), output=str(out),
                               model_size="small", subtitle_format="vtt")
        _, out_path, fmt = stub_pipeline["write"]
        assert out_path == out
        assert fmt == "vtt"


class TestPipelineWiring:
    def test_explicit_model_size_reaches_loader(
        self, tmp_path: Path, stub_pipeline: dict
    ) -> None:
        cli.transcribe_command(str(_touch_input(tmp_path)), model_size="tiny")
        assert stub_pipeline["model"][0] == "tiny"
        assert stub_pipeline["model"][1] == cli.settings.whisper_device

    def test_default_model_size_comes_from_settings(
        self, tmp_path: Path, stub_pipeline: dict
    ) -> None:
        cli.transcribe_command(str(_touch_input(tmp_path)))
        assert stub_pipeline["model"][0] == cli.settings.whisper_model_size

    def test_vad_settings_reach_detector(
        self, tmp_path: Path, stub_pipeline: dict
    ) -> None:
        cli.transcribe_command(str(_touch_input(tmp_path)), model_size="small")
        kwargs = stub_pipeline["vad_kwargs"]
        assert kwargs["threshold"] == cli.settings.vad_threshold
        assert kwargs["min_speech_duration_ms"] == cli.settings.vad_min_speech_duration_ms
        assert kwargs["min_silence_duration_ms"] == cli.settings.vad_min_silence_duration_ms

    def test_transcriber_receives_extracted_audio(
        self, tmp_path: Path, stub_pipeline: dict
    ) -> None:
        cli.transcribe_command(str(_touch_input(tmp_path)), model_size="small")
        assert stub_pipeline["transcribe"]["audio_path"] == \
            tmp_path / "episode1.temp.wav"

    def test_speech_segments_reach_transcriber(
        self, tmp_path: Path, stub_pipeline: dict
    ) -> None:
        cli.transcribe_command(str(_touch_input(tmp_path)), model_size="small")
        assert stub_pipeline["transcribe"]["speech_segments"] == \
            [{"start": 0.0, "end": 1.0}]

    def test_transcriber_receives_loaded_model(
        self, tmp_path: Path, stub_pipeline: dict
    ) -> None:
        cli.transcribe_command(str(_touch_input(tmp_path)), model_size="small")
        assert stub_pipeline["transcribe"]["model"] is \
            stub_pipeline["model_obj"]

    def test_initial_prompt_wiring_from_settings(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
        stub_pipeline: dict,
    ) -> None:
        prompt = "以下は日本語のアニメの会話です。"
        monkeypatch.setattr(cli.settings, "whisper_initial_prompt", prompt,
                            raising=False)
        cli.transcribe_command(str(_touch_input(tmp_path)), model_size="small")
        assert stub_pipeline["transcribe"]["initial_prompt"] == prompt

    def test_initial_prompt_defaults_to_none(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
        stub_pipeline: dict,
    ) -> None:
        monkeypatch.delenv("WHISPER_INITIAL_PROMPT", raising=False)
        monkeypatch.setattr(cli.settings, "whisper_initial_prompt", None,
                            raising=False)
        cli.transcribe_command(str(_touch_input(tmp_path)), model_size="small")
        assert stub_pipeline["transcribe"]["initial_prompt"] is None

    def test_write_receives_transcribed_segments(
        self, tmp_path: Path, stub_pipeline: dict
    ) -> None:
        cli.transcribe_command(str(_touch_input(tmp_path)), model_size="small")
        segments, _, _ = stub_pipeline["write"]
        assert segments == [{"start": 0.0, "end": 1.0, "text": "テスト"}]


class TestTempFileCleanup:
    def test_temp_wav_removed_after_success(
        self, tmp_path: Path, stub_pipeline: dict
    ) -> None:
        cli.transcribe_command(str(_touch_input(tmp_path)), model_size="small")
        assert not (tmp_path / "episode1.temp.wav").exists()

    def test_temp_wav_removed_when_pipeline_raises(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        def fake_extract(input_file, temp_wav):
            temp_wav.write_bytes(b"RIFF")
            return temp_wav

        monkeypatch.setattr(cli, "extract_audio", fake_extract)

        def failing_duration(audio_path):
            raise RuntimeError("ffprobe failed")

        monkeypatch.setattr(cli, "get_audio_duration", failing_duration)
        with pytest.raises(RuntimeError, match="ffprobe failed"):
            cli.transcribe_command(str(_touch_input(tmp_path)), model_size="small")
        assert not (tmp_path / "episode1.temp.wav").exists()


class TestMainEntryPoint:
    def test_main_dispatches_transcribe_command(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture,
        tmp_path: Path,
    ) -> None:
        monkeypatch.setattr(
            "sys.argv", ["nihonsub", "transcribe", str(tmp_path / "nope.mp4")]
        )
        cli.main()
        assert "not found" in capsys.readouterr().out
