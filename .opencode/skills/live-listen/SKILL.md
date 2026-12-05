---
name: Live Listen
description: Live-mode workflow — real-time system-audio transcription to a live-updating SRT, threading model, latency budget
---

Live mode captures system audio (YouTube, VLC, anime player, Zoom) and transcribes it continuously to terminal + SRT.

## CLI

```bash
nihonsub listen [--output PATH] [--model_size small]
```

- Default output: `data/output/live_YYYYMMDD_HHMMSS.srt`.
- `model_size` defaults to `small` for lower latency (file mode defaults to `medium`; live does not).
- A monitor source must exist → start playback BEFORE running; on Linux capture comes from the PulseAudio monitor via the `audio-capture` skill's ffmpeg chain.
- Ctrl+C stops cleanly: capture and threads shut down, a session summary prints.

## Threading model (src/transcription/stream.py, src/transcription/display.py)

```
[Capture thread]  ffmpeg stdout → 100 ms float32 chunks → vad_queue
[VAD thread]      buffers chunks into 512-sample frames → SpeechBuffer state machine → transcribe_queue
[Worker thread]   faster-whisper on finished speech segments → display_queue
[Main thread]     rich Live table (last 20 cues) + appends each segment to the SRT
```

All loops are daemon threads with try/except — errors surface as display entries `[VAD error: ...]` / `[transcribe error: ...]` with `id: -1`.

## SpeechBuffer state machine

- Frames of 512 samples (32 ms); pre-buffer keeps ~17 frames (~0.54 s) so speech onsets aren't clipped.
- Enters "speaking" after 10 consecutive frames with VAD prob > threshold (0.5).
- Emits a segment after 20 consecutive silent frames (~0.64 s), then resets.

## Latency budget (expected, not a bug)

| Step | Time |
|---|---|
| Buffer accumulation | ~0.5–1 s |
| VAD confirmation (10 frames) | ~0.32 s |
| Natural pause before emission (20 frames) | ~0.64 s |
| faster-whisper small | ~1–3 s |
| **Total delay** | **~3–6 s** |

## SRT behavior

- The file is truncated to empty at session start, then blocks are **appended** as segments complete, so media players can load it live.
- Timestamps are relative to session start (`HH:MM:SS,mmm`).
- Error segments (`id < 0`) are shown on screen but skipped in the SRT.
