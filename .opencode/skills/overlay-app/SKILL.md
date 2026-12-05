---
name: Overlay App
description: GUI caption overlay (PySide6) — architecture, run commands, demo mode, theming, Windows .exe packaging
---

The Kaguya-styled caption overlay: a LiveCaptions-like floating window showing
only subtitles, wrapping the CLI live pipeline. Full user docs:
`docs/features/overlay-app.md`.

## Run

```bash
python -m src app                # live captions (model_size small default)
python -m src app --demo         # scripted captions, no audio/ML needed
python -m src app --output out.srt --model_size medium --width 720
# installed script: nihonsub-app
```

## Architecture (src/app/)

- `theme.py` — ALL colors/fonts: deep plum card `rgb(26,12,20)` at 90% alpha,
  Kaguya rose accent `#e46b8a`, JP font stack (Yu Gothic UI → Meiryo → Noto Sans JP → Segoe UI).
- `overlay.py` — `CaptionOverlay(QWidget)`: flags `FramelessWindowHint |
  WindowStaysOnTopHint | Tool`, `WA_TranslucentBackground`, rounded card via
  `paintEvent`, drag via mouse events, `QSizeGrip` bottom-right, footer
  (● LIVE · model · ×) shown on hover only. `set_captions(current, previous)`.
- `controller.py` — `OverlayController`: starts LiveStream + AudioCapture on a
  daemon thread; QTimer (250 ms) drains `stream.display_queue` on the GUI
  thread; forwards segments to overlay; reuses `LiveDisplay` for SRT append;
  `demo=True` feeds scripted segments via `_FakeStream`.
- `__main__.py` — fire CLI: `python -m src app [model_size|output|width|font_size|demo]`.

## Rules

- Never touch Qt widgets from worker threads — drain queues in the GUI thread.
- Error segments (`id < 0`) render in error color, never written to SRT.
- New colors go in `theme.py`, not inline stylesheets.
- The pipeline (LiveStream/AudioCapture/LiveDisplay) is shared with CLI live
  mode — GUI changes must not break `python -m src listen`.

## Selftest + automated release testing

- `NihonSub.exe selftest` (or `python -m src.app selftest`): runs frozen-build
  diagnostics — each check in an ISOLATED subprocess (`--selftest-check <name>`
  intercept in `__main__.main()`), writes `nihonsub-selftest.json/.txt` next to
  the exe, exits 0/1. stdout is None in windowed builds — files + exit codes
  are the contract.
- Known segfault traps (both fixed in code, do not regress):
  1. `QFontDatabase.addApplicationFont()` before any QApplication exists →
     `register_bundled_fonts()` now creates the app if missing.
  2. torch loaded before Qt initialization in one process → the selftest child
     never imports torch; `src/app/__main__.py` keeps module-level imports to
     stdlib + fire only.
- `scripts/test_release.py`: downloads the latest exe from GitHub Releases,
  runs its selftest via WSL interop (`/mnt/c/Users/<user>/nihonsub-test/`),
  parses the report, prints PASS/FAIL. `--with-model` also loads whisper.
- CI (`build-windows.yml`) runs `NihonSub.exe selftest` after the build and
  GATES the release attach on it.

## Windows .exe

- Built ONLY in CI (windows-latest): `.github/workflows/build-windows.yml`
  runs tests → `pyinstaller nihonsub_app.spec` → uploads artifact → attaches
  `dist/NihonSub.exe` to GitHub Releases on version tags.
- Spec: one-file, `console=False`, `collect_data_files("silero_vad")`,
  excludes tkinter. Models download on first run (~500 MB) — do not bundle.
- PyInstaller cannot cross-compile from Linux; a local "build" on WSL produces
  a Linux binary, not the .exe.

## Docs site

- `mkdocs.yml` (Material, pink palette) builds `docs/` → GitHub Pages via
  `.github/workflows/docs.yml` on main pushes. Local preview: `mkdocs serve`.
