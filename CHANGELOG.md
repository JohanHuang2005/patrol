# Changelog

## 0.2.0 — 2026-08-07

- Rename product from AEA / auto-experiment to **patrol** (package, CLI, skills, tools).
- Project contract file: `patrol.project.yaml` (still reads legacy `aea.project.yaml`).
- Env vars prefer `PATROL_*` with `AEA_*` fallback via `patrol.env.env_get`.
- Upload CRUP protocol (`mode=resumable`) with skill-local eval / fault-inject / e2e helpers.
- Configurable write deny-list: `PATROL_FORBIDDEN_WRITE_PREFIXES`.
- Chat-first docs via `.cursor/skills/patrol-caller` (plan review → approve → daemon).
- CI, SECURITY, CODE_OF_CONDUCT; GitHub-only distribution (not PyPI).
