from pathlib import Path
from typing import BinaryIO

import numpy as np
from faster_whisper import WhisperModel
from faster_whisper.audio import decode_audio

SAMPLE_RATE = 16000
# Slices shorter than this many seconds of audio are skipped entirely.
MIN_SLICE_SECONDS = 0.2
# Audio padded around each VAD slice so Whisper has a little lead-in/lead-out.
PAD_SECONDS = 0.2


def load_model(model_size: str = "medium", device: str = "auto"):
    if device == "auto":
        import torch
        device = "cuda" if torch.cuda.is_available() else "cpu"

    compute_type = "float16" if device == "cuda" else "int8"
    return WhisperModel(model_size, device=device, compute_type=compute_type)


def transcribe(
    model,
    audio: str | Path | BinaryIO | np.ndarray,
    language: str = "ja",
    beam_size: int = 5,
    word_timestamps: bool = True,
) -> tuple[list[dict], str]:
    segments, info = model.transcribe(
        audio,
        language=language,
        beam_size=beam_size,
        word_timestamps=word_timestamps,
        vad_filter=False,
    )

    results = []
    for seg in segments:
        results.append({
            "start": seg.start,
            "end": seg.end,
            "text": seg.text.strip(),
        })

    return results, info.language


def transcribe_segments(
    model,
    segments: list[dict],
    language: str = "ja",
    beam_size: int = 5,
) -> list[dict]:
    for seg in segments:
        seg_texts, _ = transcribe(
            model, seg["audio_path"], language=language,
            beam_size=beam_size, word_timestamps=False,
        )
        seg["text"] = " ".join(s["text"] for s in seg_texts) if seg_texts else ""
    return segments


def merge_close_segments(
    segments: list[dict],
    max_gap_s: float = 1.0,
) -> list[dict]:
    """Merge speech segments separated by short gaps.

    Whisper loses accuracy on very short independent clips (no sentence
    context). Merging VAD segments that are close together gives each slice
    utterance-scale context while still skipping long silence and music.
    """
    merged: list[dict] = []
    for seg in sorted(segments, key=lambda s: s["start"]):
        if merged and seg["start"] - merged[-1]["end"] <= max_gap_s:
            merged[-1]["end"] = max(merged[-1]["end"], seg["end"])
        else:
            merged.append({"start": seg["start"], "end": seg["end"]})
    return merged


def transcribe_sliced(
    model,
    audio_path: str | Path,
    speech_segments: list[dict],
    language: str = "ja",
    beam_size: int = 5,
    initial_prompt: str | None = None,
    merge_gap_s: float = 1.0,
) -> tuple[list[dict], str]:
    """Transcribe only the VAD speech regions of `audio_path`.

    Decodes the audio once, merges segments closer than `merge_gap_s`
    into utterance-sized chunks, then transcribes each chunk as an
    independent slice padded by PAD_SECONDS on both sides (clamped to
    the audio bounds). Returned segment times are re-offset into
    original-audio time coordinates.

    Returns (results, detected_language); the language comes from the
    first transcribed slice's info, falling back to `language`.
    """
    audio = decode_audio(str(audio_path), sampling_rate=SAMPLE_RATE)
    total_samples = len(audio)

    min_samples = int(MIN_SLICE_SECONDS * SAMPLE_RATE)
    pad = int(PAD_SECONDS * SAMPLE_RATE)

    results: list[dict] = []
    detected_language: str | None = None

    for seg in merge_close_segments(speech_segments, merge_gap_s):
        start_sample = int(seg["start"] * SAMPLE_RATE)
        end_sample = int(seg["end"] * SAMPLE_RATE)
        if end_sample - start_sample < min_samples:
            continue  # too short to be worth a Whisper call

        slice_start = max(0, start_sample - pad)
        slice_end = min(total_samples, end_sample + pad)
        audio_slice = audio[slice_start:slice_end]

        segments, info = model.transcribe(
            audio_slice,
            language=language,
            beam_size=beam_size,
            word_timestamps=True,
            initial_prompt=initial_prompt,
        )

        if detected_language is None and info.language:
            detected_language = info.language

        # The slice begins `slice_start` samples into the original audio,
        # which already accounts for the padding and its clamping.
        offset = slice_start / SAMPLE_RATE
        for s in segments:
            text = s.text.strip()
            if not text:
                continue
            results.append({
                "start": s.start + offset,
                "end": s.end + offset,
                "text": text,
            })

    return results, detected_language or language
