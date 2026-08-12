# Docs — pick by role

Entry points: [English README](../README.md) · [中文 README](../README.zh-CN.md).  
Topic docs below are bilingual / progressively English.

## Users (supervise experiments)

| Doc | When |
|-----|------|
| [../README.md](../README.md) / [../README.zh-CN.md](../README.zh-CN.md) | **Main entry**: install, chat three intents, skills, artifacts |
| [DEPLOY.md](DEPLOY.md) | Install, GPU, daemon, env vars, records cleanup |
| [CONTRACT.md](CONTRACT.md) | Add `patrol.project.yaml` so training writes `metrics.jsonl` |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | No GPU, enqueue rejected, Pi timeout, resume |
| [DOWNLOAD.md](DOWNLOAD.md) | Pull server files to desktop (`scp` / mock) |
| [CODEX_BRIDGE.md](CODEX_BRIDGE.md) | Optional durable Session notification to one exact Codex thread |
| [TEAMS_WORKFLOWS_RESEARCH.md](TEAMS_WORKFLOWS_RESEARCH.md) | Teams Workflows permission/deployment research; no runtime integration |
| [templates/](templates/) | Long-task NL templates (cifar / etth1 / pendulum / occupancy) |

**Outer chat**: [`.cursor/skills/patrol-caller`](../.cursor/skills/patrol-caller/SKILL.md) (`start` / `report` / `stop`).  
Day to day, read **`report.md`**; JSON is engine state.

## Customers (write your own skill)

| Doc | When |
|-----|------|
| [CONTRIBUTING.md](CONTRIBUTING.md) § Customer / external skills | Layout, `PATROL_SKILL_PATHS`, `--skill` |
| [../examples/external_skill_stub/](../examples/external_skill_stub/) | Runnable minimal plugin |
| [CONTRIBUTING.md](CONTRIBUTING.md) § Optional isolated Agent execution | Trusted Agent instructions/tools through the same supervision CLI |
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

**Inner Pi**: [`.pi/skills/patrol-ops`](../.pi/skills/patrol-ops/SKILL.md). Agent-enabled
external Skills are isolated from that global setup; see
[CONTRIBUTING.md](CONTRIBUTING.md#optional-isolated-agent-execution).
Session `stop` and external Skill mutations share an internal `action.lock`; this is coordination,
not lifecycle state or a user-facing record. Mutations remain stopped until explicit resume.

## Terms

One **supervision task** = one session (`records/<session_id>/`).  
User artifact: `report.md`. Engine SSOT: `session.json` + `runtime.json` (debug adds full `journal.jsonl` / `debug/`).
