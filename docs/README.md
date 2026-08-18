# Docs — pick by role

Entry points: [English README](../README.md) · [中文 README](../README.zh-CN.md).  
Topic docs below are bilingual / progressively English.

| Doc | When |
|-----|------|
| [ADAPT.md](ADAPT.md) | **Wire your project or skill** (friendly checklist; start here for adaptation) |
| [CONTRACT.md](CONTRACT.md) | Exact `patrol.project.yaml` / metrics contract |
| [mcp.md](mcp.md) | MCP + Teams / drain notify |
| [CONTRIBUTING.md](CONTRIBUTING.md) | External skills + PR |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Internal layers |
| [DEPLOY.md](DEPLOY.md) | Install / GPU / env |
| [CHANGELOG.md](CHANGELOG.md) | Versions (`v1.6` / `v2.2` / `v3.2` finals · `v4.0` first · `v4.1`) |

## Users (supervise experiments)

| Doc | When |
|-----|------|
| [../README.md](../README.md) / [../README.zh-CN.md](../README.zh-CN.md) | **Main entry**: install, chat three intents, skills, artifacts |
| [DEPLOY.md](DEPLOY.md) | Install, GPU, daemon, env vars, records cleanup |
| [mcp.md](mcp.md) | Cursor/Codex MCP server + drain / mentor notify |
| [CONTRACT.md](CONTRACT.md) | Add `patrol.project.yaml` so training writes `metrics.jsonl` |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | No GPU, enqueue rejected, Pi timeout, resume |
| [DOWNLOAD.md](DOWNLOAD.md) | Pull server files to desktop (`scp` / mock) |
| [templates/](templates/) | Long-task NL templates (cifar / etth1 / pendulum / occupancy) |

**Outer chat**: [`.cursor/skills/patrol-caller`](../.cursor/skills/patrol-caller/SKILL.md) (`start` / `report` / `stop`).  
Day to day, read **`report.md`**; JSON is engine state.

## Customers (write your own skill)

| Doc | When |
|-----|------|
| [CONTRIBUTING.md](CONTRIBUTING.md) § Customer / external skills | Layout, `PATROL_SKILL_PATHS`, `--skill` |
| [../examples/external_skill_stub/](../examples/external_skill_stub/) | Runnable minimal plugin |
| [../src/patrol/skills/experiment/SKILL.md](../src/patrol/skills/experiment/SKILL.md) | Built-in experiment skill |
| [../src/patrol/skills/download/SKILL.md](../src/patrol/skills/download/SKILL.md) | Built-in download skill |

Example phrasing: “Use my `my-tune` skill to supervise a project, optimize metrics a, b, c”.

## Contributors / architecture

| Doc | When |
|-----|------|
| [ARCHITECTURE.md](ARCHITECTURE.md) | Layers, guardrails, audit chain, skill discovery |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Add built-in skills; keep CLI/records docs in sync |
| [CHANGELOG.md](CHANGELOG.md) | Version history |
| [SECURITY.md](SECURITY.md) / [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) | Security & conduct |

**Inner Pi**: [`.pi/skills/patrol-ops`](../.pi/skills/patrol-ops/SKILL.md).

## Terms

One **supervision task** = one session (`records/<session_id>/`).  
User artifact: `report.md`. Engine SSOT: `session.json` + `runtime.json` (debug adds full `journal.jsonl` / `debug/`).
