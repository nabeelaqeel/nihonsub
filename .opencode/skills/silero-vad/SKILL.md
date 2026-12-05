---
name: Silero VAD
description: silero-vad v6 usage rules — 512-sample minimum chunks, direct TorchScript call, float32 tensors, streaming state machine
---

How voice activity detection works in NihonSub (file mode: src/audio/processor.py; live mode: src/transcription/stream.py) and the v6 API traps.

## Calling the model (live/streaming)

silero-vad v6 returns a TorchScript `RecursiveScriptModule`. Call it **directly**:

```python
tensor = torch.from_numpy(chunk).unsqueeze(0).float()   # MUST be float32
prob = vad(tensor, 16000).item()                        # speech probability 0..1
```

- There is NO `.process_chunk()` method on v6 — calling it raises AttributeError (and if it happens in a daemon thread, it dies silently).
- Input must be float32: float64 input raises `RuntimeError: expected scalar type Double but found Float`.

## Chunk size rule

`sample_rate / chunk_length` must be **> 31.25**:

| Chunk @16 kHz | Ratio | Result |
|---|---|---|
| 480 samples (30 ms) | 33.33 | too short → ValueError crash |
| 512 samples (32 ms) | 31.25 | OK (project standard: `FRAME_SIZE = 512`) |

Stream code accumulates incoming chunks and slices exact 512-sample frames before VAD.

## File mode

`get_speech_timestamps(audio_path, vad_model, threshold=0.5, min_speech_duration_ms=250, min_silence_duration_ms=500)`:

1. Loads via soundfile → mono (mean axis=1) → float32 → linear-interp resample to 16 kHz → `torch.from_numpy(wav).unsqueeze(0)`.
2. Calls `silero_vad.get_speech_timestamps(..., return_seconds=True)` → list of `{"start": float, "end": float}` in **seconds**.

## Streaming state machine (SpeechBuffer)

- Threshold default 0.5; pre-buffer of 17 frames (~0.54 s) prepended at speech onset.
- → "speaking" after `min_speech_frames = 10` consecutive frames above threshold (~0.32 s).
- Emits `{"audio": np.ndarray float32, "start", "end"}` after `min_silence_frames = 20` consecutive silent frames (~0.64 s), then resets.

## Threading note

All pipeline threads are daemon threads — an unhandled exception kills a thread with NO output. Every loop (capture read, VAD, worker) must wrap its body in try/except. stream.py's VAD/worker loops report exceptions to `display_queue` as `{"id": -1, "text": "[VAD error: ...]"}` entries.
