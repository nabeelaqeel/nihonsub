---
name: Audio Capture
description: System-audio capture internals — PulseAudio monitor discovery, ffmpeg f32le pipe chain, platform fallbacks, known gotchas
---

How `AudioCapture` (src/audio/capture.py) grabs system audio, and the gotchas that cost us debugging time.

## Platform selection

- **Linux**: ffmpeg reading the PulseAudio (PipeWire-compatible) monitor source. Requires ffmpeg on PATH and an ACTIVE monitor source.
- **Windows**: ffmpeg WASAPI loopback device if available; else sounddevice with a loopback-ish device (voicemeeter/vaio/cable/stereo-mix keywords); VB-Cable as manual fallback.
- **macOS**: ffmpeg AVFoundation with BlackHole/Soundflower (`brew install blackhole-2ch` + Multi-Output Device).

## Linux monitor discovery

```bash
pactl list sources short | grep monitor
```

`_find_pulse_monitor()` returns the FIRST line whose second field ends in `.monitor`. The monitor only exists while its sink exists — start playback first if it's missing.

## The capture chain (live mode)

```
system audio → sink monitor → ffmpeg → 16 kHz mono float32 LE on stdout pipe
```

```bash
ffmpeg -f pulse -i <monitor> -ac 1 -ar 16000 -f f32le pipe:1
```

- The reader loop chunks stdout in 100 ms reads (1600 samples), with leftover-byte handling to keep float32 alignment across partial reads.
- ffmpeg stderr is sent to DEVNULL; check exit behavior via the process object, not stderr.

## Hard-won gotchas (do not regress these)

1. **`PULSE_SOURCE` + sounddevice does NOT work on PipeWire.** Setting `os.environ["PULSE_SOURCE"]` before `sounddevice.InputStream(device="pulse")` yields all-zero chunks — PulseAudio's default-source override doesn't survive PipeWire's compatibility layer. Always capture via the ffmpeg subprocess.
2. **`-sample_fmt f32le` is not a valid ffmpeg option** (exit code 234, "Invalid sample format"). The only correct spelling is `-f f32le`, which sets container and sample format together.
3. **ffmpeg must be on PATH** — `RuntimeError: ffmpeg not found` → install (`sudo apt install ffmpeg` / `brew install ffmpeg`).

## Quick manual test of the capture chain

```bash
pactl list sources short | grep monitor        # 1. find monitor name
ffmpeg -f pulse -i <monitor> -ac 1 -ar 16000 -f f32le pipe:1 > /tmp/opencode/cap.f32   # 2. play audio, Ctrl+C
python -c "import numpy as np, soundfile as sf; d=np.fromfile('/tmp/opencode/cap.f32',dtype=np.float32); print(len(d), d.min(), d.max())"  # 3. expect nonzero min/max
```
