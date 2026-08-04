# Contributing

## Add a skill

1. Create `src/aea/skills/<name>/skill.py` — implement hooks in `skills/base.py`
2. Declare `capabilities` on `SkillInfo` (e.g. `project_root`, `campaign`, `upload`)
3. Put device/task policy defaults in the skill package (e.g. `defaults.py`), not in `src/aea/*.py`
4. Add `SKILL.md` — short doc (documentation only; not loaded at runtime)
5. Add a test under `tests/`

Skills are **auto-discovered** from `src/aea/skills/*/skill.py` (classes named `*Skill`).
No manual edit of `skills/__init__.py` is required.

Skills are **Python plugins**. `SKILL.md` is documentation only.

### Config ownership (option A)

| Lives in skill | Lives in agent runtime |
|----------------|------------------------|
| Hardware idle thresholds, queue depth | Session schedule / wakeups |
| Sanity bounds, explore/patrol timing | GPU query mechanism (`nvidia-smi`) |
| Campaign budgets, NL draft heuristics | Guardrails enforcement, engine loop |
| Task-specific keywords / project discovery | Capability lookup, plan lifecycle |

`aea.project.yaml` remains the **experiment project contract** (launch command, metric,
whitelist). Skills draft **executable** fields into `session.json` `draft_spec`/`spec`;
semantic notes go to `intent`（勿把 `proposal_notes` 留给 runner）。

### Docs to keep in sync

Changing records layout or outer CLI surface? Update at least:

- `docs/ARCHITECTURE.md`, `docs/DEPLOY.md`, `docs/TROUBLESHOOTING.md`, `docs/CONTRACT.md`
- `.cursor/skills/aea-caller/SKILL.md`（外层）
- `.pi/skills/aea-ops/SKILL.md` / `aea-contract/SKILL.md`（内层）
- `src/aea/skills/*/SKILL.md` when skill config shape changes
- `README.md` if the user-facing flow changes

## Dev

```bash
python3 -m pip install -e ".[dev]"
pytest -q
```
