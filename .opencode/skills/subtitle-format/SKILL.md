---
name: Subtitle Format
description: SRT/VTT generation rules in NihonSub — timestamp formats, write_subtitles API, live append behavior
---

How subtitle files are produced in NihonSub (src/subtitle/generator.py + src/transcription/display.py).

## Core API

```python
write_subtitles(segments: list[dict], output_path, fmt: str = "srt") -> Path
```

- `segments` items: `{"start": float_seconds, "end": float_seconds, "text": str}`.
- Empty/whitespace-only text cues are skipped entirely.
- If the output suffix doesn't match `fmt`, the suffix is corrected (e.g. `.mp4` → `.srt`).
- `fmt` is only `srt` or `vtt` — anything else raises ValueError.

## Format rules

| | SRT | VTT |
|---|---|---|
| Header | none | first line `WEBVTT` |
| Separator | comma: `HH:MM:SS,mmm` | dot: `HH:MM:SS.mmm` |
| Cue index | 1-based, sequential | 1-based, sequential |

Block shape (both): index line, `start --> end`, text, blank line. Built via `format_timestamp(seconds, fmt)`.

## Live-mode SRT (src/transcription/display.py)

- `LiveDisplay` truncates the SRT to empty at session start, then **appends** each completed segment so players can load the file live.
- Timestamps are relative to session start (`seg.start - session_start`).
- Segments with `id < 0` (error placeholders like `[VAD error: ...]`) are skipped in the file.
- Live SRT is written by `LiveDisplay._append_srt`, NOT by `write_subtitles` — changes to block formatting must cover both paths.

## Japanese subtitle sanity cues

- Expect kanji/kana mix typical of spoken Japanese; long pure-romaji runs or mojibake (�) indicate a problem.
- Anime dialogue cues are short — a cue much longer than ~30 s or ~100 chars suggests missed segmentation (check VAD thresholds).
- `utf-8` encoding everywhere (`write_text(..., encoding="utf-8")`).
