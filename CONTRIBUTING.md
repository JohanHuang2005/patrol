# Contributing

## Product entry

Primary UX: human chats in Cursor / Codex / Claude → `.cursor/skills/patrol-caller` →
`supervise start` (plan for review) → approve → daemon. Do not teach the full CLI as the
daily surface.

## Add a skill

1. Create `src/patrol/skills/<name>/skill.py` — implement hooks in `skills/base.py`
2. Declare `capabilities` on `SkillInfo` (e.g. `project_root`, `campaign`, `upload`)
3. Put device/task policy defaults in the skill package (e.g. `defaults.py`), not in `src/patrol/*.py`
4. Add `SKILL.md` — short doc (documentation only; not loaded at runtime)
5. Add a test under `tests/`
6. Keep task-specific helpers **inside the skill package** (`python -m patrol.skills.<name>…`).
   **Do not** add one-off scripts under `scripts/` — that directory only has `patrol.sh` and `pi.sh`.

Skills are **auto-discovered** from `src/patrol/skills/*/skill.py` (classes named `*Skill`).
No manual edit of `skills/__init__.py` is required.

### Config ownership

| Lives in skill | Lives in agent runtime |
|----------------|------------------------|
| Hardware idle thresholds, queue depth | Session schedule / wakeups |
| Sanity bounds, explore/patrol timing | GPU query mechanism (`nvidia-smi`) |
| Campaign budgets, NL draft heuristics | Guardrails enforcement, engine loop |
| Task-specific keywords / project discovery | Capability lookup, plan lifecycle |

`patrol.project.yaml` remains the **experiment project contract** (launch command, metric,
whitelist). Skills draft **executable** fields into `session.json` `draft_spec`/`spec`.

### Docs to keep in sync

Changing records layout or outer CLI surface? Update at least:

- `docs/ARCHITECTURE.md`, `docs/DEPLOY.md`, `docs/TROUBLESHOOTING.md`, `docs/CONTRACT.md`
- `docs/UPLOAD_CRUP.md` when upload/CRUP behavior changes
- `.cursor/skills/patrol-caller/SKILL.md`（外层）
- `.pi/skills/patrol-ops/SKILL.md` / `patrol-contract/SKILL.md`（内层）
- `src/patrol/skills/*/SKILL.md` when skill config shape changes
- `README.md` if the user-facing flow changes

## Dev

```bash
python3 -m pip install -e ".[dev]"
pytest -q
```
