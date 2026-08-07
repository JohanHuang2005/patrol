# Changelog

## 0.2.0 — 2026-08-07

- Product rename to **patrol** (package, CLI, skills, Pi tools, GitHub repo).
- Project contract: `patrol.project.yaml` only (`patrol_version`).
- Env vars: `PATROL_*` only (no legacy aliases).
- Upload CRUP (`mode=resumable`) with helpers under `src/patrol/skills/upload/`.
- Configurable write deny-list: `PATROL_FORBIDDEN_WRITE_PREFIXES`.
- Chat-first UX via `.cursor/skills/patrol-caller`.
- Community docs under `docs/` (CHANGELOG, CONTRIBUTING, SECURITY, CODE_OF_CONDUCT); CI workflow.
- GitHub-only distribution (not PyPI).
