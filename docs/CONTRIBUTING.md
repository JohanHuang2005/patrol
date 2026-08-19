# Contributing

> 用户总入口：[../README.md](../README.md)。  
> **客户只想挂自己的 skill** → 直接看下方 [Customer / external skills](#customer--external-skills)。  
> **给本仓库提 PR / 加内置 skill** → 全篇都相关。

## Product entry

Primary UX: human chats in Cursor / Codex / Claude → `.cursor/skills/patrol-caller` →
`supervise start`（短计划人审）→ approve → daemon. Do not teach the full CLI as the
daily surface. Users should read `report.md`, not JSON dumps.

## Add a skill

### Built-in (this repo)

1. Create `src/patrol/skills/<name>/skill.py` — implement hooks in `skills/base.py`
2. Declare `capabilities` on `SkillInfo` (e.g. `project_root`, `campaign`, `download`)
3. Put device/task policy defaults in the skill package (e.g. `defaults.py`), not in `src/patrol/*.py`
4. Add `SKILL.md` — short doc (documentation only; not loaded at runtime)
5. Add a test under `tests/`
6. Keep task-specific helpers **inside the skill package** (`python -m patrol.skills.<name>…`).
   **Do not** add one-off scripts under `scripts/` — that directory only has `patrol.sh` and `pi.sh`.

Built-in skills are auto-discovered from `src/patrol/skills/*/skill.py`.

### Customer / external skills

Customers keep their own skill packages (same `skill.py` shape) **outside** this repo:

```text
~/.patrol/skills/my-tune/
  skill.py          # required — class name ends with Skill
  SKILL.md          # optional — for humans / outer agents
  defaults.py       # optional
```

Discovery roots (merged; **external same-name overrides built-in**):

1. `PATROL_SKILL_PATHS` — `:`-separated directories (each child with `skill.py`, or the dir itself)
2. `~/.patrol/skills/` if present
3. CLI `--skill-path DIR` (repeatable; may appear before the subcommand)

```bash
export PATROL_SKILL_PATHS=$HOME/my-skills
./scripts/patrol.sh skills
./scripts/patrol.sh supervise start --skill my-tune \
  --text "Use my-tune to supervise /path/to/project, optimize score, val_acc"
# or
./scripts/patrol.sh --skill-path $HOME/my-skills supervise start --skill my-tune --text "…"
```

Chat phrasing the outer agent understands: skill 名 + 项目路径 + 一个或多个指标（第一个为主指标）。

See [`examples/external_skill_stub/`](../examples/external_skill_stub/) for a minimal template.  
Built-in references: [`experiment/SKILL.md`](../src/patrol/skills/experiment/SKILL.md), [`download/SKILL.md`](../src/patrol/skills/download/SKILL.md).

### Config ownership

| Lives in skill | Lives in agent runtime |
|----------------|------------------------|
| Hardware idle thresholds, queue depth | Session schedule / wakeups |
| Sanity bounds, explore/patrol timing | GPU query mechanism (`nvidia-smi`) |
| Campaign budgets, NL draft heuristics | Guardrails enforcement, engine loop |
| Task-specific keywords / project discovery | Capability lookup, plan lifecycle |
| Optional mentor notify (`enrich_notify`: goal/best metrics, …) | Drain detect + webhook/Teams/file dispatch |

`enrich_notify` is **optional** — older external skills without it still load. Implement it when you want skill-specific Teams / inbox text; otherwise core notify keeps a generic card.

`patrol.project.yaml` remains the **experiment project contract** (launch command, metric,
whitelist). Skills draft **executable** fields into `session.json` `draft_spec`/`spec`.  
实验 / skill 适配（含「不用大搬家」）：[ADAPT.md](ADAPT.md)。契约细节：[CONTRACT.md](CONTRACT.md)。

### Docs to keep in sync

Changing records layout, skill discovery, or outer CLI surface? Update at least:

- Root [`README.md`](../README.md)（用户路由表）
- [`docs/README.md`](README.md)、`ADAPT.md`、`ARCHITECTURE.md`、`DEPLOY.md`、`CONTRACT.md`、`TROUBLESHOOTING.md`、`mcp.md`
- `docs/DOWNLOAD.md` when download skill behavior changes
- `.cursor/skills/patrol-caller/SKILL.md`（外层）
- `.pi/skills/patrol-ops/SKILL.md` / `patrol-contract/SKILL.md`（内层）
- `src/patrol/skills/*/SKILL.md` when skill config shape changes

## Dev

```bash
python3 -m pip install -e ".[dev]"
pytest -q
```
