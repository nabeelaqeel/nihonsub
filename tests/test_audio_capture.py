"""Unit tests for src/audio/capture.py — platform detection and read-loop logic.

All subprocesses and platform calls are monkeypatched; nothing here touches
real audio hardware or requires Linux specifically.
"""

from types import SimpleNamespace

import numpy as np
import pytest

from src.audio import capture as capture_mod


def _patch_run(monkeypatch: pytest.MonkeyPatch, stdout: str = "", stderr: str = "",
               returncode: int = 0):
    calls: list[dict] = []

    def fake_run(cmd, **kwargs):
        calls.append({"cmd": cmd, **kwargs})
        return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=returncode)

    monkeypatch.setattr(capture_mod.subprocess, "run", fake_run)
    return calls


def _patch_run_raising(monkeypatch: pytest.MonkeyPatch, exc: Exception):
    def fake_run(cmd, **kwargs):
        raise exc

    monkeypatch.setattr(capture_mod.subprocess, "run", fake_run)


class TestFindPulseMonitor:
    def test_first_monitor_source_wins(self, monkeypatch: pytest.MonkeyPatch) -> None:
        stdout = "\n".join([
            "0. alsa_output.pci.analog-stereo module-alsa-card.c s16le 2ch 44100Hz IDLE",
            "1. alsa_output.pci.analog-stereo.monitor module-alsa-card.c s16le 2ch 44100Hz IDLE",
            "2. alsa_output.usb.output.monitor module-alsa-card.c s16le 2ch 48000Hz IDLE",
        ])
        _patch_run(monkeypatch, stdout=stdout)
        assert capture_mod._find_pulse_monitor() == "alsa_output.pci.analog-stereo.monitor"

    def test_no_monitor_source_returns_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        stdout = "0. alsa_output.pci.analog-stereo module s16le 2ch 44100Hz IDLE\n"
        _patch_run(monkeypatch, stdout=stdout)
        assert capture_mod._find_pulse_monitor() is None

    def test_empty_output_returns_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _patch_run(monkeypatch, stdout="")
        assert capture_mod._find_pulse_monitor() is None

    def test_malformed_lines_are_skipped(self, monkeypatch: pytest.MonkeyPatch) -> None:
        stdout = "onlyonefield\n\n0. x.monitor m s16le 2ch 44100Hz IDLE\n"
        _patch_run(monkeypatch, stdout=stdout)
        assert capture_mod._find_pulse_monitor() == "x.monitor"

    def test_invokes_pactl_list_sources_short(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls = _patch_run(monkeypatch, stdout="0. x.monitor m s16le 2ch 44100Hz IDLE\n")
        capture_mod._find_pulse_monitor()
        assert calls[0]["cmd"] == ["pactl", "list", "sources", "short"]
        assert calls[0]["text"] is True

    def test_missing_pactl_returns_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # pactl not installed -> _capture_config should raise its friendly
        # RuntimeError, not a raw FileNotFoundError.
        _patch_run_raising(monkeypatch, FileNotFoundError("pactl"))
        assert capture_mod._find_pulse_monitor() is None


class FakeStdout:
    """Scripted read() responses; exhausted stream returns EOF (b"")."""

    def __init__(self, reads: list[bytes]) -> None:
        self._reads = list(reads)

    def read(self, size: int) -> bytes:
        if not self._reads:
            return b""
        return self._reads.pop(0)


def _make_capture(stdout: FakeStdout, running: bool = True) -> capture_mod.AudioCapture:
    """AudioCapture bypassing __init__ (which probes real capture devices)."""
    cap = capture_mod.AudioCapture.__new__(capture_mod.AudioCapture)
    cap.target_sr = 16000
    cap._running = running
    cap._ffmpeg_process = SimpleNamespace(stdout=stdout)
    received: list[np.ndarray] = []
    cap._callback = received.append
    cap._received = received
    return cap


class TestReadLoop:
    def test_partial_reads_realigned_to_float32_frames(self) -> None:
        values = np.arange(3200, dtype=np.float32)  # 12800 bytes
        raw = values.tobytes()
        # split at 2 (mid-float) and 6400 (chunk boundary)
        cap = _make_capture(FakeStdout([raw[:2], raw[2:6400], raw[6400:]]))
        cap._read_loop()
        assert len(cap._received) == 2
        np.testing.assert_array_equal(cap._received[0], values[:1600])
        np.testing.assert_array_equal(cap._received[1], values[1600:])

    def test_realigned_chunks_are_one_dim_float32(self) -> None:
        values = np.array([1.5, -2.5, 0.25], dtype=np.float32)
        raw = values.tobytes()  # 12 bytes, split 1 / 7 / 4
        cap = _make_capture(FakeStdout([raw[:1], raw[1:8], raw[8:]]))
        cap._read_loop()
        received = cap._received
        # 1 + 7 bytes = 8 = two whole floats; the 4-byte remainder is one more
        assert len(received) == 2
        for chunk in received:
            assert chunk.dtype == np.float32
            assert chunk.ndim == 1
        np.testing.assert_array_equal(np.concatenate(received), values)

    def test_no_callback_when_only_partial_frame_seen(self) -> None:
        cap = _make_capture(FakeStdout([b"\x00\x00"]))  # 2 bytes: half a float
        cap._read_loop()
        assert cap._received == []

    def test_eof_terminates_loop(self) -> None:
        cap = _make_capture(FakeStdout([]))
        cap._read_loop()  # immediate EOF, must return without error
        assert cap._received == []

    def test_stopped_capture_reads_nothing(self) -> None:
        class ReadCounter(FakeStdout):
            reads_requested = 0

            def read(self, size: int) -> bytes:
                self.reads_requested += 1
                return super().read(size)

        stdout = ReadCounter([])
        cap = _make_capture(stdout, running=False)
        cap._read_loop()
        assert stdout.reads_requested == 0
        assert cap._received == []

    def test_callback_exception_does_not_kill_loop(
        self, capsys: pytest.CaptureFixture
    ) -> None:
        values = np.arange(3200, dtype=np.float32)
        raw = values.tobytes()
        cap = _make_capture(FakeStdout([raw[:6400], raw[6400:]]))
        calls: list[np.ndarray] = []

        def flaky_callback(chunk: np.ndarray) -> None:
            calls.append(chunk)
            raise RuntimeError("downstream pipeline exploded")

        cap._callback = flaky_callback
        cap._read_loop()
        # The second chunk is still delivered after the first raised.
        assert len(calls) == 2
        np.testing.assert_array_equal(calls[0], values[:1600])
        np.testing.assert_array_equal(calls[1], values[1600:])

    def test_callback_exception_prints_traceback(
        self, capsys: pytest.CaptureFixture
    ) -> None:
        raw = np.zeros(1600, dtype=np.float32).tobytes()
        cap = _make_capture(FakeStdout([raw]))

        def boom(chunk: np.ndarray) -> None:
            raise RuntimeError("boom")

        cap._callback = boom
        cap._read_loop()
        captured = capsys.readouterr()
        assert "Traceback" in captured.err
        assert "RuntimeError: boom" in captured.err

    def test_valueerror_from_callback_is_contained(self) -> None:
        # ValueError is caught by the outer read-except (would break the
        # loop) — the inner callback guard must contain it first.
        raw = np.arange(3200, dtype=np.float32).tobytes()
        cap = _make_capture(FakeStdout([raw[:6400], raw[6400:]]))
        calls: list[np.ndarray] = []

        def raising_callback(chunk: np.ndarray) -> None:
            calls.append(chunk)
            raise ValueError("bad chunk")

        cap._callback = raising_callback
        cap._read_loop()
        assert len(calls) == 2


class TestCaptureConfig:
    def _patch_platform(self, monkeypatch: pytest.MonkeyPatch, os_name: str,
                        ffmpeg: bool = True) -> None:
        monkeypatch.setattr(capture_mod, "_os_name", lambda: os_name)
        monkeypatch.setattr(capture_mod, "_detect_ffmpeg", lambda: ffmpeg)

    def test_linux_with_monitor_uses_pulse(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._patch_platform(monkeypatch, "Linux")
        monkeypatch.setattr(
            capture_mod, "_find_pulse_monitor", lambda: "alsa_output.x.monitor"
        )
        cfg = capture_mod._capture_config()
        assert cfg == {
            "engine": "ffmpeg",
            "args": ["-f", "pulse", "-i", "alsa_output.x.monitor"],
        }

    def test_linux_without_ffmpeg_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._patch_platform(monkeypatch, "Linux", ffmpeg=False)
        with pytest.raises(RuntimeError, match="ffmpeg not found"):
            capture_mod._capture_config()

    def test_linux_without_monitor_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._patch_platform(monkeypatch, "Linux")
        monkeypatch.setattr(capture_mod, "_find_pulse_monitor", lambda: None)
        with pytest.raises(RuntimeError, match="No PulseAudio monitor source found"):
            capture_mod._capture_config()

    def test_windows_with_wasapi_device(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._patch_platform(monkeypatch, "Windows")
        monkeypatch.setattr(
            capture_mod, "_find_wasapi_ffmpeg", lambda: "Speakers (loopback)"
        )
        cfg = capture_mod._capture_config()
        assert cfg == {
            "engine": "ffmpeg",
            "args": ["-f", "wasapi", "-i", "Speakers (loopback)"],
        }

    def test_windows_falls_back_to_sounddevice(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._patch_platform(monkeypatch, "Windows")
        monkeypatch.setattr(capture_mod, "_find_wasapi_ffmpeg", lambda: None)
        monkeypatch.setattr(
            capture_mod, "_find_sounddevice_device", lambda: (3, "CABLE Input")
        )
        cfg = capture_mod._capture_config()
        assert cfg == {
            "engine": "sounddevice",
            "device_index": 3,
            "device_name": "CABLE Input",
        }

    def test_windows_without_any_device_raises(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._patch_platform(monkeypatch, "Windows")
        monkeypatch.setattr(capture_mod, "_find_wasapi_ffmpeg", lambda: None)
        monkeypatch.setattr(capture_mod, "_find_sounddevice_device", lambda: None)
        with pytest.raises(RuntimeError, match="No audio capture device found"):
            capture_mod._capture_config()

    def test_darwin_uses_avfoundation_index(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._patch_platform(monkeypatch, "Darwin")
        monkeypatch.setattr(capture_mod, "_find_avfoundation_device", lambda: 0)
        cfg = capture_mod._capture_config()
        assert cfg == {"engine": "ffmpeg", "args": ["-f", "avfoundation", "-i", "0:none"]}

    def test_unsupported_platform_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._patch_platform(monkeypatch, "Plan9")
        with pytest.raises(RuntimeError, match="Unsupported platform"):
            capture_mod._capture_config()


class TestWasapiDeviceList:
    STDERR = (
        "ffmpeg version 6.0 Copyright (c) 2000-2023\n"
        "Input #0, wasapi, from 'dummy':\n"
        "WASAPI audio devices (2 found):\n"
        "\n"
        'Device #0: "Speakers (Realtek High Definition Audio)"\n'
        'Device #1: "Speakers (Realtek High Definition Audio) (loopback)"\n'
    )

    def test_parses_only_loopback_devices(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _patch_run(monkeypatch, stderr=self.STDERR, returncode=1)
        devices = capture_mod._list_wasapi_devices()
        assert devices == ["Speakers (Realtek High Definition Audio) (loopback)"]

    def test_ffmpeg_missing_returns_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _patch_run_raising(monkeypatch, FileNotFoundError("ffmpeg"))
        assert capture_mod._find_wasapi_ffmpeg() is None

    def test_no_loopback_devices_gives_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        stderr = 'WASAPI audio devices (1 found):\nDevice #0: "Speakers"\n'
        _patch_run(monkeypatch, stderr=stderr, returncode=1)
        assert capture_mod._find_wasapi_ffmpeg() is None


class TestSounddeviceFallback:
    @pytest.fixture(autouse=True)
    def _require_sounddevice(self) -> None:
        try:
            import sounddevice  # noqa: F401
        except Exception:
            # OSError (missing PortAudio lib) is common on headless hosts
            pytest.skip("sounddevice/PortAudio not importable on this host")

    def _patch_query(self, monkeypatch: pytest.MonkeyPatch,
                     devices: list[dict]) -> None:
        monkeypatch.setattr("sounddevice.query_devices", lambda *a, **k: devices)

    def test_prefers_priority_keyword_devices(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._patch_query(monkeypatch, [
            {"name": "Microphone (Realtek)", "max_input_channels": 2},
            {"name": "CABLE Output (VB-Audio)", "max_input_channels": 2},
        ])
        assert capture_mod._find_sounddevice_device() == (1, "CABLE Output (VB-Audio)")

    def test_skips_output_only_devices(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._patch_query(monkeypatch, [{"name": "Speakers", "max_input_channels": 0}])
        assert capture_mod._find_sounddevice_device() is None

    def test_falls_back_to_first_input_device(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._patch_query(monkeypatch, [{"name": "USB Microphone",
                                         "max_input_channels": 1}])
        assert capture_mod._find_sounddevice_device() == (0, "USB Microphone")


class TestSounddeviceImportFailure:
    """Import failures must degrade to None — sounddevice raises OSError
    (missing PortAudio), not just ImportError, on real Windows hosts."""

    @staticmethod
    def _break_import(monkeypatch: pytest.MonkeyPatch, exc: Exception) -> None:
        import builtins
        real_import = builtins.__import__

        def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "sounddevice":
                raise exc
            return real_import(name, globals, locals, fromlist, level)

        monkeypatch.setattr(builtins, "__import__", fake_import)

    def test_oserror_on_import_returns_none(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._break_import(monkeypatch, OSError("PortAudio library not found"))
        assert capture_mod._find_sounddevice_device() is None

    def test_importerror_on_import_returns_none(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._break_import(monkeypatch, ImportError("No module named 'sounddevice'"))
        assert capture_mod._find_sounddevice_device() is None


class TestAVFoundationList:
    STDERR = (
        "[AVFoundation input device @ 0x7f800] AVFoundation audio devices:\n"
        "[AVFoundation input device @ 0x7f800] [0] BlackHole 2ch\n"
        "[AVFoundation input device @ 0x7f800] [1] Ambient Soundtrack Pro\n"
        "[AVFoundation input device @ 0x7f800] AVFoundation video devices:\n"
        "[AVFoundation input device @ 0x7f800] [0] Capture screen 0\n"
    )

    def _patch(self, monkeypatch: pytest.MonkeyPatch, stderr: str) -> None:
        _patch_run(monkeypatch, stderr=stderr, returncode=1)

    def test_parses_audio_devices_with_indices(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._patch(monkeypatch, self.STDERR)
        devices = capture_mod._list_avfoundation_devices()
        assert devices == [
            {"index": 0, "name": "BlackHole 2ch"},
            {"index": 1, "name": "Ambient Soundtrack Pro"},
        ]

    def test_prefers_blackhole(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._patch(monkeypatch, self.STDERR)
        assert capture_mod._find_avfoundation_device() == 0

    def test_prefers_soundflower_over_first(self, monkeypatch: pytest.MonkeyPatch) -> None:
        stderr = (
            "[AVFoundation input device @ 0x1] AVFoundation audio devices:\n"
            "[AVFoundation input device @ 0x1] [0] Ambient\n"
            "[AVFoundation input device @ 0x1] [2] SoundflowerBed 2ch\n"
        )
        self._patch(monkeypatch, stderr)
        assert capture_mod._find_avfoundation_device() == 2

    def test_falls_back_to_first_audio_device(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stderr = (
            "[AVFoundation input device @ 0x1] AVFoundation audio devices:\n"
            "[AVFoundation input device @ 0x1] [3] Ambient\n"
        )
        self._patch(monkeypatch, stderr)
        assert capture_mod._find_avfoundation_device() == 3

    def test_no_audio_devices_returns_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        stderr = "[AVFoundation input device @ 0x1] AVFoundation video devices:\n"
        self._patch(monkeypatch, stderr)
        assert capture_mod._find_avfoundation_device() is None

    def test_parses_indev_spelling_identically(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Some ffmpeg versions log "[AVFoundation indev @ 0x…]" instead of
        # "[AVFoundation input device @ 0x…]" — parse both.
        stderr = self.STDERR.replace(
            "[AVFoundation input device @", "[AVFoundation indev @"
        )
        self._patch(monkeypatch, stderr)
        assert capture_mod._list_avfoundation_devices() == [
            {"index": 0, "name": "BlackHole 2ch"},
            {"index": 1, "name": "Ambient Soundtrack Pro"},
        ]

    def test_indev_spelling_prefers_blackhole(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stderr = self.STDERR.replace(
            "[AVFoundation input device @", "[AVFoundation indev @"
        )
        self._patch(monkeypatch, stderr)
        assert capture_mod._find_avfoundation_device() == 0

    def test_mixed_spellings_are_parsed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stderr = (
            "[AVFoundation input device @ 0x1] AVFoundation audio devices:\n"
            "[AVFoundation indev @ 0x1] [0] BlackHole 2ch\n"
            "[AVFoundation input device @ 0x1] [1] Ambient Soundtrack Pro\n"
            "[AVFoundation indev @ 0x1] AVFoundation video devices:\n"
            "[AVFoundation input device @ 0x1] [0] Capture screen 0\n"
        )
        self._patch(monkeypatch, stderr)
        assert capture_mod._list_avfoundation_devices() == [
            {"index": 0, "name": "BlackHole 2ch"},
            {"index": 1, "name": "Ambient Soundtrack Pro"},
        ]


class TestDetectFfmpeg:
    def test_ffmpeg_present(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _patch_run(monkeypatch)
        assert capture_mod._detect_ffmpeg() is True

    def test_ffmpeg_missing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _patch_run_raising(monkeypatch, FileNotFoundError("ffmpeg"))
        assert capture_mod._detect_ffmpeg() is False
