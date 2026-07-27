# Contributing

## Layout

```
src/aea/           # installable Python package
tests/             # pytest
docs/              # user docs (start with DEPLOY.md)
examples/          # sample experiment projects (Experiment-skill)
campaigns/         # legacy/portable campaign YAML
scripts/           # thin CLI wrappers (aea.sh, run.sh, pi.sh)
integrations notes:# .pi/ + pi/ — optional Pi agent surface
records/           # runtime state (gitignored)
archive/           # deprecated assets
python/src -> src  # compatibility symlink for old PYTHONPATH
```

## Dev setup

```bash
python3 -m pip install -e ".[dev]"
pytest -q
./scripts/aea.sh skills
```

## Add a skill

1. Create `src/aea/skills/<name>/skill.py` implementing the hooks in `skills/base.py`
2. Register it in `src/aea/skills/__init__.py`
3. Add a smoke test under `tests/`

## PR checklist

- [ ] `pytest -q` passes
- [ ] No new absolute machine paths (`/home/...`, A800-only defaults)
- [ ] Docs updated if CLI/surface changed
