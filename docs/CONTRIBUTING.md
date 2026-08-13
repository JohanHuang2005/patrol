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
4. Add `SKILL.md` — short doc. It is documentation-only unless the Skill explicitly opts into
   isolated Agent execution (below).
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

### Optional isolated Agent execution

An external Skill may opt in by returning `SkillInfo(..., agent_enabled=True)`. The package then has
one fixed resource layout:

```text
my-agent-skill/
  skill.py          # deterministic Skill hooks; frozen and hashed at approval
  SKILL.md          # required Agent instructions; frozen and hashed
  pi/index.ts       # optional Pi extension/tools; frozen and hashed
```

The package's resolved path must remain under one of the configured external Skill roots. Approval
hard-fails on Skill validation errors, missing/untrusted resources, invalid Agent settings, an
oversized package, or more than one selected Skill containing `pi/index.ts`. Patrol hashes every
regular file in the small Skill package (up to 512 files / 32 MiB), so imported helpers cannot change
silently; symlinks are rejected. Put generated files and outputs outside the Skill package.

An Agent-enabled Skill may optionally implement:

```python
def agent_defaults(self) -> dict[str, object]:
    return {"provider": "approved-provider", "model": "approved-model", "thinking": "high"}

def review_summary(self, config) -> dict[str, object]:
    return {"summary_lines": ["short resolved boundary"], "authorization": {}}

def agent_decision(self, store, ref, actions) -> AgentDecision:
    return AgentDecision(invoke=True, reason="new evidence")
```

`agent_defaults()` lets the Skill propose the provider/model/thinking values that the existing plan
review displays and approval freezes. Multiple selected Agent Skills with conflicting defaults are
rejected. `review_summary()` may add a bounded human-readable authorization summary to the existing
`review_required` response; it does not create a second approval interface.

Returning `invoke=False` skips Pi for that tick without stopping the scheduler. When the method is
absent, the existing runtime behavior is retained. `tools()` / `ToolSpec` remains briefing metadata;
only the frozen `pi/index.ts` registers executable Pi tools.

At approval Patrol atomically freezes the task/intent, Skill config and source identity, resource
hashes, provider/model/thinking, static schedule settings, and budgets. `SKILL.md` and the generated
briefing share the approved context-byte bound. Isolated Pi wakes use a fresh no-session process,
disable global extensions, default Skills, built-in tools, and context files, then inject only the
frozen `SKILL.md` as the Agent's instructions and load the optional extension. Resource changes,
exhausted pre-action budgets, and bounded consecutive failures stop the Session with a recorded
reason. Pi JSON events make extension tool errors part of that failure policy; a skipped Agent tick
does not erase an earlier provider/tool failure. This adds no CLI command: use the same `supervise start`, `session`, `report`, `stop`, and
`run resume` surfaces.

### Optional notification events

Notification policy stays outside the generic Session engine and training contract. A Skill with
Sessions created from `patrol-codex` bind to that exact connection at draft time. A Skill with
explicit evidence requiring outer review may call `ask_codex(...)`, then consume one
`NotificationOutbox(store).take_decision()`. The only decisions are natural-language `continue` and
`wait_user`; the Skill decides when to ask and how to apply a reply inside its frozen authority.
One Codex Bridge may serialize several registered Sessions. Without it there is no Codex delivery.
See [CODEX_BRIDGE.md](CODEX_BRIDGE.md).

### Config ownership

| Lives in skill | Lives in agent runtime |
|----------------|------------------------|
| Hardware idle thresholds, queue depth | Session schedule / wakeups |
| Sanity bounds, explore/patrol timing | GPU query mechanism (`nvidia-smi`) |
| Campaign budgets, NL draft heuristics | Guardrails enforcement, engine loop |
| Task-specific keywords / project discovery | Capability lookup, plan lifecycle |

`patrol.project.yaml` remains the **experiment project contract** (launch command, metric,
whitelist). Skills draft **executable** fields into `session.json` `draft_spec`/`spec`.  
实验项目怎么写契约：[CONTRACT.md](CONTRACT.md)。

### Docs to keep in sync

Changing records layout, skill discovery, or outer CLI surface? Update at least:

- Root [`README.md`](../README.md)（用户路由表）
- [`docs/README.md`](README.md)、`ARCHITECTURE.md`、`DEPLOY.md`、`CONTRACT.md`、`TROUBLESHOOTING.md`、`CODEX_BRIDGE.md`
- `docs/DOWNLOAD.md` when download skill behavior changes
- `.cursor/skills/patrol-caller/SKILL.md`（外层）
- `.pi/skills/patrol-ops/SKILL.md` / `patrol-contract/SKILL.md`（内层）
- `src/patrol/skills/*/SKILL.md` when skill config shape changes

## Dev

```bash
python3 -m pip install -e ".[dev]"
pytest -q
```
