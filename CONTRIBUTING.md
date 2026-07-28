# Contributing

## Add a skill

1. `src/aea/skills/<name>/skill.py` — implement hooks in `skills/base.py`
2. `src/aea/skills/<name>/SKILL.md` — short doc
3. Register in `src/aea/skills/__init__.py`
4. Add a test under `tests/`

Skills are **Python plugins**. `SKILL.md` is documentation only.

## Dev

```bash
python3 -m pip install -e ".[dev]"
pytest -q
```
