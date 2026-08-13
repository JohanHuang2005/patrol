# patrol

[![CI](https://github.com/JohanHuang2005/patrol/actions/workflows/ci.yml/badge.svg)](https://github.com/JohanHuang2005/patrol/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)

**English** | [中文](README.zh-CN.md)

Chat-first experiment supervision: tell Cursor / Codex / Claude what to watch and which metrics to improve → the agent drafts a **short plan** → you approve → a background daemon monitors and explores configs inside a whitelist.

You only need three intents: **start / report / stop**.

> GitHub: [JohanHuang2005/patrol](https://github.com/JohanHuang2005/patrol) · **not on PyPI** · install with `pip install -e .` · MIT

---

## Which doc should I read?

Start here, then jump:

| You want… | Go here |
|-----------|---------|
| **5-minute smoke** (toy dry-run) | [Quick start](#quick-start) below |
| **Wire your training project** | [docs/CONTRACT.md](docs/CONTRACT.md) (`patrol.project.yaml` + metrics) |
| **Install, GPU, daemon, env vars** | [docs/DEPLOY.md](docs/DEPLOY.md) |
| **Use your own skill** | [Bring your own skill](#bring-your-own-skill) → [examples/external_skill_stub](examples/external_skill_stub/) → [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) |
| **Pull server files to your desktop** | [docs/DOWNLOAD.md](docs/DOWNLOAD.md) |
| **Stuck / enqueue rejected / no GPU** | [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) |
| **Long-task chat templates** | [docs/templates/](docs/templates/) |
| **Optionally hand a finished Session back to Codex** | [docs/CODEX_BRIDGE.md](docs/CODEX_BRIDGE.md) |
| **How layers fit together** | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| **PR / add a built-in skill** | [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) |
| **Docs index** | [docs/README.md](docs/README.md) |

Day to day, read **`report.md`**. Open `--records-mode debug` only when debugging.

---

## Quick start

### 1. Install

```bash
git clone https://github.com/JohanHuang2005/patrol.git
cd patrol
python3 -m pip install -e ".[dev]"
ln -sfn "$(pwd)/.cursor/skills/patrol-caller" ~/.cursor/skills/patrol-caller
ln -sfn "$(pwd)/.cursor/skills/patrol-caller" ~/.codex/skills/patrol-caller
```

Optional inner Pi (Node ≥ 22): `cd pi && npm install && cd ..`, then copy `.pi/agent/models.example.json` → `models.json` (and `trust`). Details: [DEPLOY.md](docs/DEPLOY.md).

### 2. Chat (recommended)

1. In Cursor / Codex / Claude, say for example:  
   “Supervise `examples/toy_project`, dry-run, improve score”
2. The agent **read-only** inspects the project, then shows a **short plan** (project, metrics, whitelist, seed, GPUs…) for your review.
3. After you approve, the agent runs with `--approve --daemon`.
4. “Report” → progress; “Stop” → end.

Scope: exploration = whitelist `enqueue` (not Optuna / grid search); failed runs are not auto-retried with the same config.

### 3. CLI smoke (no Pi)

```bash
./scripts/patrol.sh supervise start --text "Supervise examples/toy_project, dry-run, improve score"
# After reviewing the short plan:
./scripts/patrol.sh supervise start --text "…" --approve --daemon
./scripts/patrol.sh supervise report --session <id>
./scripts/patrol.sh supervise stop --session <id>
```

Full CLI lives in [DEPLOY.md](docs/DEPLOY.md) / [ARCHITECTURE.md](docs/ARCHITECTURE.md) — not required for daily use.

---

## Bring your own skill

Built-in `experiment` / `download` are reference implementations. You can plug in your own skill (directory with `skill.py`) and say:

> Use my `my-tune` skill to supervise `/path/to/project`, optimize `score` and `val_acc`

```bash
# A: user directory
mkdir -p ~/.patrol/skills
ln -sfn /path/to/my-tune ~/.patrol/skills/my-tune

# B: env var (multiple roots separated by :)
export PATROL_SKILL_PATHS=$HOME/my-skills

# C: one-shot
./scripts/patrol.sh --skill-path /path/to/parent skills
./scripts/patrol.sh supervise start \
  --skill my-tune --skill-path /path/to/parent \
  --text "Use my-tune to supervise … optimize a,b,c"
```

Minimal template: [examples/external_skill_stub](examples/external_skill_stub/). Protocol: [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md).

With multiple metrics, the first is primary (ranking); the rest are `secondary_metrics` (shown in reports).

External Skills that need their own isolated Agent tools can opt in without another CLI. Patrol
freezes and loads only that trusted Skill's `SKILL.md` and optional `pi/index.ts`; see
[Contributing](docs/CONTRIBUTING.md#optional-isolated-agent-execution).

`stop` is serialized with Skill mutations: it waits for any already-started mutation and prevents a
later mutation from starting until an explicit resume. Resume refuses while the prior daemon is
still terminating.

Optional: start the TUI with `patrol-codex` instead of `codex` to let the matching Patrol Sessions
return to that already-open conversation. It accepts the same TUI options, for example
`patrol-codex -C /workspace`; without `-p`, Codex keeps the normal default profile. Each invocation
has its own local App Server and connection identity, so several open TUI windows cannot select one another. See
[Codex Bridge](docs/CODEX_BRIDGE.md).

---

## Example projects

| Scenario | Where | Notes |
|----------|-------|-------|
| Smoke | `examples/toy_project` | Dry plan → approve → tick |
| Image classification | `examples/cifar100_resnet` | Improve `val_acc` |
| MNIST | `examples/mnist_cnn` | Small CNN baseline |
| Time series | `examples/etth1_forecast` | Lower `val_mse` |
| World model | `examples/pendulum_world_model` | Whitelist exploration |
| External skill stub | `examples/external_skill_stub` | Minimal customer plugin |
| Server → desktop | `download` skill | [DOWNLOAD.md](docs/DOWNLOAD.md) |

Wire your own experiment after satisfying [CONTRACT.md](docs/CONTRACT.md).

---

## Artifacts you actually need

One supervision = one `records/<session_id>/`:

| You need | Meaning |
|----------|---------|
| **`report.md`** | Progress and results (`supervise report`) |
| Short plan / chat summary | Shown in chat; approve before run |

| Engine internals (usually ignore) | Meaning |
|-----------------------------------|---------|
| `session.json` / `runtime.json` | State machine for the daemon |
| `journal.jsonl` | Normal mode: few `trial` / `spec_revise` events; full audit with `--records-mode debug` |
| `debug/` | Debug mode only |

---

## Repo map

| Path | Role |
|------|------|
| `src/patrol/` | Core package + built-in skills |
| `examples/` | Sample experiments and external skill stub |
| `docs/` | Topic docs ([docs/README.md](docs/README.md)) |
| `.cursor/skills/patrol-caller` | Outer chat three-intent skill |
| `.pi/` / `pi/` | Optional inner Pi |
| `scripts/patrol.sh` / `pi.sh` | Script entrypoints |
| `patrol-codex` | Optional injectable Codex TUI; owns its App Server and Bridge |
| `records/` | Runtime (gitignored) |

```bash
./scripts/patrol.sh skills   # list discovered skills (incl. external)
```

---

## Next steps

- Deploy & ops → [docs/DEPLOY.md](docs/DEPLOY.md)  
- Contract & overrides → [docs/CONTRACT.md](docs/CONTRACT.md)  
- Troubleshooting → [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)  
- Contributing / security → [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) · [docs/SECURITY.md](docs/SECURITY.md) · [docs/CHANGELOG.md](docs/CHANGELOG.md)
