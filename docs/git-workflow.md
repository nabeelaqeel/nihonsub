# Git Workflow

NihonSub uses a simple two-branch model: `staging` for integration, `main` for stable releases.

## Branch model

```
main      (stable — tagged releases only)
  ▲
  └── merge --no-ff when staging is verified   ← release step
staging   (integration — default working branch)
  ▲
  └── PR / merge from feature branches
feat/* fix/* docs/* chore/*   (short-lived, cut from staging)
```

| Branch | Purpose | Rules |
|--------|---------|-------|
| `main` | Production-ready, tagged versions (`v0.1`, `v0.2`, …) | Only receives merges from `staging` (and hotfixes). Never commit directly. |
| `staging` | Integration of all ongoing work | Default branch for development. Should always be runnable. |
| `feat/*`, `fix/*`, `docs/*`, `chore/*` | One change per branch | Cut from `staging`, merged back into `staging`, deleted after merge. |

## Why this model (and not more branches)

- **Solo/small team, simple project** — a `develop` branch or release branches would add ceremony with no benefit. Two long-lived branches is the minimum that still gives a safety gate.
- **Windows-first development** — current work targets Windows, while `main` reflects the Linux-verified state. `staging` is where cross-platform changes are verified *before* they become releases on `main`.
- **Releases stay clean** — `main` only ever moves at tagged release points, so every tag is a known-good state.

## Day-to-day development

```bash
# 1. Start from the latest staging
git checkout staging
git pull origin staging

# 2. Cut a feature branch
git checkout -b feat/my-feature

# 3. Work + commit with Conventional Commits
git commit -m "feat: add vtt output toggle"

# 4. Push and merge back into staging (PR or local merge)
git push -u origin feat/my-feature
git checkout staging && git merge --no-ff feat/my-feature && git push origin staging
git branch -d feat/my-feature
```

## Releasing

```bash
# 1. Verify staging (tests pass, features work)
# 2. Merge to main
git checkout main && git pull origin main
git merge --no-ff staging
# 3. Tag and push
git tag v0.3
git push origin main v0.3
# 4. Write the release notes
#    docs/releases/v0.3.md + link it in docs/index.md
```

## Hotfixes

```bash
git checkout -b fix/critical-bug main   # cut from main, not staging
# ... fix, commit ...
git checkout main && git merge --no-ff fix/critical-bug && git tag v0.2.1
git checkout staging && git merge --no-ff fix/critical-bug   # keep staging in sync
git push origin main staging
```

## Rules

- **Conventional Commits** always: `feat:`, `fix:`, `docs:`, `refactor:`, `chore:`.
- **Never commit** generated media (`data/input/*`, `data/output/*` are gitignored) or `.env`.
- `staging` must stay runnable — if a merge breaks it, fixing it outranks new work.
- Branch names: lowercase, hyphenated, prefixed (`feat/`, `fix/`, `docs/`, `chore/`).
- User-facing docs (`docs/`, `README.md`) update in the same branch as the behavior change.
