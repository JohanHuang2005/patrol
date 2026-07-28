# Deploy

## Install

```bash
python3 -m pip install -e .
python3 -m pip install -e ".[mcp,dev]"   # optional
```

## Flow

```bash
./scripts/aea.sh plan start --text "监督 examples/toy_project，提高 score，gpus=[0]"
# read printed plan.md — whitelist/objective/seed proposed by skill
./scripts/aea.sh plan revise --session <id> --text "…"   # optional
./scripts/aea.sh plan approve --session <id>
./scripts/aea.sh run start --session <id> --foreground --no-pi
./scripts/aea.sh report --session <id>
```

## Layout

```
src/aea/          package (CLI, runtime, skills)
tests/
docs/             DEPLOY + CONTRACT
examples/         sample projects with aea.project.yaml
scripts/aea.sh    CLI
scripts/pi.sh     optional Pi chat
.pi/ + pi/        optional Pi agent install
records/          runtime sessions (gitignored)
```

## Skills

- Code: `src/aea/skills/<name>/skill.py`
- Doc: `src/aea/skills/<name>/SKILL.md`

## MCP

```json
{
  "mcpServers": {
    "aea": {
      "command": "python3",
      "args": ["-m", "aea.mcp_server"],
      "cwd": "/path/to/auto-experiment-agentic",
      "env": { "PYTHONPATH": "/path/to/auto-experiment-agentic/src" }
    }
  }
}
```
