# Changelog

## Unreleased

## 1.9.0 — 2026-08-10

Public open-source polish after the v1 line.

- English-primary README with full [README.zh-CN.md](../README.zh-CN.md) switch
- Root community pointers: `CONTRIBUTING` / `SECURITY` / `CODE_OF_CONDUCT` / `CHANGELOG`
- Tip sanitization: neutralize lab / internal naming in docs, configs, and surface errors
- `download` skill: `watch` mode for Cursor-drag progress via `/proc` fd offset

Git tag: `v1.9` · Package: `1.9.0`

## 1.8.0 — 2026-08-10

- Replace built-in `upload` skill with lean `download` (`scp` | `mock` | `copy`); see [DOWNLOAD.md](DOWNLOAD.md)

Git tag: `v1.8` · Package: `1.8.0`

## 1.7.0 — 2026-08-10

- Pluggable external / customer skills (`PATROL_SKILL_PATHS`, `--skill-path`, `--skill`)
- Secondary metrics naming; leaner normal-mode reports
- User-facing docs routing from the root README

Git tag: `v1.7` · Package: `1.7.0`

## 1.6.0 — 2026-08-07 (v1 final)

Open-source **patrol** release (final of the v1 line).

- Product rename to **patrol** (package, CLI, skills, Pi tools, GitHub repo)
- Project contract: `patrol.project.yaml` + `PATROL_*` only
- Built-in `upload` skill (replaced by `download` in 1.8.0)
- Chat-first UX via `.cursor/skills/patrol-caller`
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
| **v1.6** | **v1 final** |

### Post-v1

| Tag | Theme |
|-----|--------|
| v1.7 | External skills + docs routing |
| v1.8 | Lean `download` skill |
| **v1.9** | **This release** (OSS polish + watch) |
