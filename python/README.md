# Deprecated package path

The installable package now lives at the repo root:

- `../pyproject.toml`
- `../src/aea/`

`python/src` is a **symlink to `../src`** so legacy `PYTHONPATH=.../python/src`
(and already-running patrol scripts) keep working.
