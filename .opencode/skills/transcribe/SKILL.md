---
name: Transcribe
description: File-mode transcription workflow for NihonSub — CLI usage, model selection, output verification, quality iteration
---

File mode converts a video/audio file into a Japanese subtitle file (.srt/.vtt).

## CLI

```bash
nihonsub transcribe <input> [--output PATH] [--model_size SIZE] [--subtitle_format srt|vtt]
# equivalent: python -m src transcribe <input> ...
```

- Input: any ffmpeg-readable file (mp4, mkv, mp3, wav, m4a). Usual location: `data/input/`.
- Default output: input path with `.srt` suffix (e.g. `episode1.mp4` → `episode1.srt` next to it). A temp `<input>.temp.wav` is created during processing and deleted afterward.
- `subtitle_format` accepts `srt` (default) or `vtt`.

## What the pipeline does (src/)

1. `extract_audio` (src/audio/extractor.py): ffmpeg → 16 kHz mono `pcm_s16le` wav.
2. `get_speech_timestamps` (src/audio/processor.py): silero-vad speech regions, returned in **seconds** (`return_seconds=True`).
3. `load_model` (src/transcription/engine.py): faster-whisper; device `auto` → cuda (`float16`) if available else cpu (`int8`).
4. `transcribe`: `language="ja"`, `beam_size=5`, `word_timestamps=True`, `vad_filter=False` (VAD already applied).
5. `write_subtitles` (src/subtitle/generator.py) writes the file and returns its Path.

## Model selection

| Model | VRAM | Speed | Quality |
|---|---|---|---|
| tiny | ~1GB | Very fast | Poor |
| base | ~1GB | Fast | OK |
| small | ~2GB | Moderate | Good |
| medium (default) | ~5GB | Slow | Very good |
| large-v3 | ~10GB | Very slow | Best |

Default `medium` is the balance for Japanese. Use `small`/`base` for fast iteration, `large-v3` for final passes.

## Settings (src/config.py, overridable via `.env`, no env prefix)

- `whisper_model_size=medium`, `whisper_device=auto`, `subtitle_format=srt`
- `vad_threshold=0.5`, `vad_min_speech_duration_ms=250`, `vad_min_silence_duration_ms=500`

## Verification & iteration

Console output reports: audio duration, speech segment count, detected language (must be `ja`), transcribed segment count, output path.

- Wrong language detected → wrong audio or model; investigate before tuning.
- Too few segments / missed speech → lower `vad_threshold`.
- Choppy, fragmented cues → raise `vad_min_silence_duration_ms`.
- Slow runs → drop one model size.

For deep output QA, hand the file to the `subtitle-reviewer` subagent.
