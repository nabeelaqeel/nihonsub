# Development

## Setup

```bash
git clone https://github.com/nabeelaqeel/nihonsub.git
cd nihonsub

python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Adding Dependencies

Add the package to `pyproject.toml` under `[project] dependencies`, then:

```bash
pip install -e .
```

## Code Conventions

- **Type hints** everywhere
- **Threading** for live pipeline (capture / VAD / transcription / display)
- **Pydantic models** for all data schemas
- **Absolute imports** within the package (`from src.audio.capture import ...`)
- **Conventional Commits** for git messages (`feat:`, `fix:`, `docs:`, `refactor:`, etc.)

## Running Tests

```bash
pip install -e ".[dev]"   # pytest is a dev extra
pytest tests/
```

Use the repo venv (`.venv/bin/pytest tests/`) — system python is PEP 668-locked and has no project deps.

## Making Changes

See [git-workflow.md](git-workflow.md) for the full branch model and release process.

1. Branch from `staging` (the integration branch): `git checkout staging && git checkout -b feat/my-feature`
2. Make changes, commit with conventional commit messages
3. Merge back into `staging` (PR or local `--no-ff` merge)
4. Releases: when `staging` is verified, merge to `main`, tag (`v0.x`), push — see the doc for exact steps

## Pull Request Checklist

- [ ] Code compiles and imports without errors
- [ ] Type hints present on all new functions
- [ ] Tests pass (if applicable)
- [ ] `AGENTS.md` updated if architecture has changed
- [ ] `docs/` updated if user-facing behavior has changed
