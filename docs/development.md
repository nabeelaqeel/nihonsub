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

All development happens on `main` (trunk-based):

1. Keep `main` up to date: `git checkout main && git pull`
2. Make changes, commit with conventional commit messages (a short `feat/*`/`fix/*` branch is fine for risky work — merge it back promptly)
3. Keep the suite green before pushing: `.venv/bin/pytest tests/ -q`
4. Releases: tag `main` (`git tag v0.x && git push origin v0.x`) — CI builds the Windows .exe and attaches it to the Release

## Pull Request Checklist

- [ ] Code compiles and imports without errors
- [ ] Type hints present on all new functions
- [ ] Tests pass (if applicable)
- [ ] `AGENTS.md` updated if architecture has changed
- [ ] `docs/` updated if user-facing behavior has changed
