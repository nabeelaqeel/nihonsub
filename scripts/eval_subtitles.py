"""Evaluate generated subtitles against a reference SRT (ground truth).

Compares a NihonSub-generated SRT with a reference SRT for the same episode
and reports Japanese-appropriate metrics (CER — character error rate — not
WER, since Japanese has no spaces).

Usage:
    .venv/bin/python scripts/eval_subtitles.py <generated.srt> <reference.srt> [--window 60]

Normalization makes fansub formatting comparable with raw ASR output:
1. Parse SRT blocks -> (start, end, text).
2. Drop cues whose text is only parenthesized groups (SFX/music markers like （爆発音）).
3. Strip ALL parenthetical groups (speaker tags （藤原(ふじわら)）, furigana, inline notes).
4. NFKC-normalize (full-width -> half-width, e.g. ｂｉｅｎｔｏｔ -> bientot).
5. Keep only han/kana (Lo), latin letters (Ll/Lu), digits (Nd) — punctuation,
   symbols and whitespace are dropped.
"""

from __future__ import annotations

import argparse
import difflib
import re
import sys
import unicodedata
from pathlib import Path


def parse_srt(path: str | Path) -> list[dict]:
    """Parse an SRT file into [{start: float, end: float, text: str}]."""
    raw = Path(path).read_text(encoding="utf-8-sig")
    blocks = re.split(r"\n\s*\n", raw.strip())
    cue_re = re.compile(
        r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*"
        r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
    )
    cues: list[dict] = []
    for block in blocks:
        lines = [ln for ln in block.strip().splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        m = cue_re.search(lines[1])
        text_start = 2
        if not m:
            m = cue_re.search(lines[0])
            text_start = 1
        if not m:
            continue
        h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(g) for g in m.groups())
        start = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000
        end = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000
        text = "\n".join(lines[text_start:]).strip()
        cues.append({"start": start, "end": end, "text": text})
    cues.sort(key=lambda c: c["start"])
    return cues


def _strip_parentheticals(text: str) -> str:
    """Remove every (...)/（...） group, innermost first (handles nesting)."""
    prev = None
    while prev != text:
        prev = text
        text = re.sub(r"[（(][^（）()]*[）)]", "", text)
    return text


def normalize_text(text: str) -> str:
    """Fansub formatting -> bare spoken Japanese (kanji/kana/latin/digits only)."""
    text = unicodedata.normalize("NFKC", text)
    text = _strip_parentheticals(text)
    return "".join(
        ch
        for ch in text
        if unicodedata.category(ch)[0] == "L" or unicodedata.category(ch) == "Nd"
    )


def normalize_cues(cues: list[dict]) -> list[dict]:
    """Drop SFX-only cues and attach normalized text."""
    out = []
    for cue in cues:
        norm = normalize_text(cue["text"])
        if norm:
            out.append({**cue, "norm": norm})
    return out


def edit_distance(a: str, b: str) -> int:
    """Approximate char-level edit distance via difflib opcodes."""
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    edits = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        edits += max(i2 - i1, j2 - j1)
    return edits


def cer(ref: str, hyp: str) -> float:
    """Character error rate = edits / len(ref); 1.0 if ref is empty."""
    if not ref:
        return 1.0 if hyp else 0.0
    return edit_distance(ref, hyp) / len(ref)


def corpus_cer(ref_cues: list[dict], hyp_cues: list[dict]) -> float:
    ref_text = "".join(c["norm"] for c in ref_cues)
    hyp_text = "".join(c["norm"] for c in hyp_cues)
    return cer(ref_text, hyp_text)


def window_cers(
    ref_cues: list[dict],
    hyp_cues: list[dict],
    window_s: float = 60.0,
) -> list[dict]:
    """CER per time window — locates the worst regions (music, SFX, songs)."""
    if not ref_cues:
        return []
    duration = ref_cues[-1]["end"]
    rows = []
    for w_start in _frange(0.0, duration, window_s):
        w_end = w_start + window_s
        ref_w = _concat_overlapping(ref_cues, w_start, w_end)
        hyp_w = _concat_overlapping(hyp_cues, w_start, w_end)
        if ref_w:
            rows.append(
                {
                    "start": w_start,
                    "end": w_end,
                    "ref_chars": len(ref_w),
                    "hyp_chars": len(hyp_w),
                    "cer": cer(ref_w, hyp_w),
                }
            )
    return rows


def _frange(start: float, stop: float, step: float) -> list[float]:
    vals = []
    v = start
    while v < stop:
        vals.append(v)
        v += step
    return vals


def _concat_overlapping(cues: list[dict], w_start: float, w_end: float) -> str:
    parts = []
    for cue in cues:
        if cue["end"] <= w_start or cue["start"] >= w_end:
            continue
        parts.append(cue["norm"])
    return "".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("generated", help="SRT produced by nihonsub")
    parser.add_argument("reference", help="reference (ground truth) SRT")
    parser.add_argument("--window", type=float, default=60.0, help="window size in s")
    parser.add_argument(
        "--worst", type=int, default=5, help="how many worst windows to show"
    )
    args = parser.parse_args()

    gen_path = Path(args.generated)
    if not gen_path.exists():
        print(f"Error: generated file not found: {gen_path}")
        return 2

    ref_cues = normalize_cues(parse_srt(args.reference))
    hyp_cues = normalize_cues(parse_srt(gen_path))

    ref_total = sum(len(c["norm"]) for c in ref_cues)
    hyp_total = sum(len(c["norm"]) for c in hyp_cues)

    print(f"Reference cues: {len(ref_cues)}  ({ref_total} normalized chars)")
    print(f"Generated cues: {len(hyp_cues)}  ({hyp_total} normalized chars)")
    if ref_total:
        print(f"Char capture ratio: {hyp_total / ref_total:.1%} of reference length")
    print()

    score = corpus_cer(ref_cues, hyp_cues)
    print(f"Corpus CER: {score:.1%}  (lower is better; 0% = perfect)")
    print()

    rows = window_cers(ref_cues, hyp_cues, window_s=args.window)
    if rows:
        avg = sum(r["cer"] * r["ref_chars"] for r in rows) / max(
            sum(r["ref_chars"] for r in rows), 1
        )
        print(f"Window CER ({args.window:.0f}s windows, char-weighted avg): {avg:.1%}")
        print(f"Worst {args.worst} windows:")
        for r in sorted(rows, key=lambda r: r["cer"], reverse=True)[: args.worst]:
            t0 = f"{int(r['start'] // 60):02d}:{int(r['start'] % 60):02d}"
            t1 = f"{int(r['end'] // 60):02d}:{int(r['end'] % 60):02d}"
            print(
                f"  {t0}-{t1}  CER {r['cer']:6.1%}   "
                f"(ref {r['ref_chars']} chars, gen {r['hyp_chars']})"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
