# auto-experiment-agentic

周期性 Agent 平台：**自然语言 → 计划确认 → 动态唤醒 → Skill 执行 → 完整记录 → 报告**。

实验监督是 **Experiment-skill**；周期上传等是独立 skill。MCP 与 Pi 共用同一核心。

## Install

```bash
python3 -m pip install -e .
# optional
python3 -m pip install -e ".[mcp,dev]"
```

## Quick start

```bash
./scripts/aea.sh plan start --text "监督 examples/toy_project，提高 score，每 10 分钟看一次"
./scripts/aea.sh plan revise --session <id> --text "…"   # optional
./scripts/aea.sh plan approve --session <id>
./scripts/aea.sh run tick --session <id>
./scripts/aea.sh report --session <id>
```

See **[docs/DEPLOY.md](docs/DEPLOY.md)** and **[CONTRIBUTING.md](CONTRIBUTING.md)**.

## Repository layout

| Path | Role |
|------|------|
| `src/aea/` | Python package (CLI, runtime, skills) |
| `tests/` | pytest smoke tests |
| `docs/` | Documentation |
| `examples/` | Sample experiment projects |
| `campaigns/` | Legacy campaign YAML (still supported) |
| `scripts/` | Thin wrappers (`aea.sh`, `run.sh`, `pi.sh`) |
| `.pi/`, `pi/` | Optional Pi agent surface |
| `records/` | Runtime sessions (gitignored) |
| `archive/` | Deprecated campaigns/assets |
| `python/src` | Symlink → `src` (compat for old `PYTHONPATH`) |

## Skills

```bash
./scripts/aea.sh skills
```

- `experiment` — monitor training, fill idle GPUs, whitelist explore
- `upload` — periodic upload + verify (local mock supported)

## Legacy

`./scripts/run.sh campaigns/<name>.yaml` still works. Prefer `plan` / `run`.
