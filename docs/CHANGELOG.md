# Changelog

## Unreleased

- Replace built-in `upload`/CRUP with lean `download` skill (`scp` | `mock` | `copy`); see `docs/DOWNLOAD.md`

## 1.6.0 — 2026-08-07 (v1 final)

Open-source **patrol** release (final of the v1 line).

- Product rename to **patrol** (package, CLI, skills, Pi tools, GitHub repo)
- Project contract: `patrol.project.yaml` + `PATROL_*` only
- Built-in `upload` skill with CRUP (later replaced by `download` in Unreleased)
- Chat-first UX via `.cursor/skills/patrol-caller`; local clone `~/projects/patrol`
- Configurable write deny-list: `PATROL_FORBIDDEN_WRITE_PREFIXES`
- CI (pytest 3.10/3.12); queue-depth unit test works without `nvidia-smi`
- Community docs under `docs/`

Git tag: `v1.6`

### Earlier v1 milestones

| Tag | Theme |
|-----|--------|
| v1.0 | NL session + pluggable skills |
| v1.1 | Skills-only (drop campaign CLI) |
| v1.2 | Guardrails and budgets |
| v1.3 | GPU ownership / explore guards |
| v1.4 | Records SSOT + caller skill |
| v1.5 | Human contract + GPU packing |
| **v1.6** | **This release** |
