# Changelog

## Unreleased

## 2.2.0 — 2026-08-10 (v2 final)

Final release of the **v2** line. Headline: **external / customer skills** without forking patrol.

- Discover skills via `PATROL_SKILL_PATHS`, `~/.patrol/skills/`, or `--skill-path` (same-name external overrides built-in)
- Same `skill.py` shape as built-ins; template at [`examples/external_skill_stub/`](../examples/external_skill_stub/); see [CONTRIBUTING.md](CONTRIBUTING.md)
- English-primary README with full [README.zh-CN.md](../README.zh-CN.md) switch
- Root community pointers: `CONTRIBUTING` / `SECURITY` / `CODE_OF_CONDUCT` / `CHANGELOG`
- Tip sanitization: neutralize lab / internal naming in docs, configs, and surface errors
- `download` skill: `watch` mode for Cursor-drag progress via `/proc` fd offset

Git tag: `v2.2` · Package: `2.2.0`

## 2.1.0 — 2026-08-10

- Replace built-in `upload` skill with lean `download` (`scp` | `mock` | `copy`); see [DOWNLOAD.md](DOWNLOAD.md)

Git tag: `v2.1` · Package: `2.1.0`

## 2.0.0 — 2026-08-10

Start of the v2 line after v1.6 final.

- Pluggable external / customer skills (`PATROL_SKILL_PATHS`, `--skill-path`, `--skill`)
- Secondary metrics naming; leaner normal-mode reports
- User-facing docs routing from the root README

Git tag: `v2.0` · Package: `2.0.0`

## 1.6.0 — 2026-08-07 (v1 final)

Open-source **patrol** release (final of the v1 line).

- Product rename to **patrol** (package, CLI, skills, Pi tools, GitHub repo)
- Project contract: `patrol.project.yaml` + `PATROL_*` only
- Built-in `upload` skill (replaced by `download` in 2.1.0)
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

### v2 line

| Tag | Theme |
|-----|--------|
| v2.0 | External skills + docs routing |
| v2.1 | Lean `download` skill |
| **v2.2** | **v2 final** (external skills + OSS polish + watch) |
