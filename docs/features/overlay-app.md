# Overlay App (Windows GUI)

A Kaguya-styled, LiveCaptions-like caption window: a clean floating bar that
shows only the subtitles — frameless, always-on-top, draggable anywhere,
resizable. The pipeline is identical to CLI live mode (faster-whisper +
silero-vad, fully local).

## Run

```bash
# from a project checkout
python -m src app

# options
python -m src app --model_size medium      # better quality (slower)
python -m src app --output my_session.srt  # write SRT while showing captions
python -m src app --width 720 --font_size 30
python -m src app --demo                   # scripted captions, no audio capture
```

After `pip install -e .`, the same app is available as `nihonsub-app`.

## Using the window

| Action | How |
|---|---|
| Move | drag anywhere on the caption card |
| Resize | drag the grip in the bottom-right corner |
| Footer (status + close) | hover over the card — hides automatically |
| Stop | `×` in the footer, or Ctrl+C in the terminal |

## SRT output

With `--output` (or auto-named `data/output/live_<timestamp>.srt` when started
from a project checkout), every completed segment appends to the SRT file
exactly like CLI live mode — media players can load it live.

## Model download (first run)

The whisper model downloads on first launch (~500 MB for `small`) into the
local Hugging Face cache, then starts instantly afterwards. The footer shows
`Loading model… (first run downloads it)` during this.

## Demo mode

`--demo` runs the UI with scripted Japanese captions and no audio capture —
useful for trying the look, testing positions/themes, and CI screenshots.

## Windows .exe

`NihonSub.exe` is built by GitHub Actions on every tagged release
(`.github/workflows/build-windows.yml`, spec in `nihonsub_app.spec`):

1. Open the repo's **Releases** page
2. Download `NihonSub.exe` from the latest release
3. Run it — the model downloads on first launch, then it works offline

No Python installation required on the target machine.

### Build the .exe locally on Windows

```powershell
git checkout staging && git pull
python -m venv .venv ; .venv\Scripts\activate
pip install -e ".[build]"
pyinstaller nihonsub_app.spec --noconfirm
# → dist\NihonSub.exe
```

First run of the exe downloads the whisper model (~500 MB for `small`) to the
local Hugging Face cache, then starts instantly afterwards. If the build
fails, capture the last ~30 lines of pyinstaller output and the
`build/NihonSub/warn-NihonSub.txt` file — that pinpoints the missing module.

## Architecture

```
[AudioCapture]  → chunks → [LiveStream: VAD + whisper threads]
                                   │ display_queue
                       [OverlayController: QTimer drain (250 ms)]
                                   │
                       [CaptionOverlay: current + previous line]
                                   └── LiveDisplay → SRT append
```

- `src/app/theme.py` — palette (deep plum card, Kaguya rose accent, JP font stack)
- `src/app/overlay.py` — frameless window: drag, resize grip, hover footer, rounded translucent paint
- `src/app/controller.py` — pipeline bridge; `demo` mode injects scripted segments
- `src/app/__main__.py` — fire CLI (`python -m src app`), shares CLI live mode's pipeline modules
