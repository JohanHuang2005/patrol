# Deploy AEA

## What you get

- **Core**: NL → plan confirm → dynamic schedule → transcript/changes → report
- **Skills**: `experiment`, `upload` (extensible)
- **Surfaces**: CLI; optional **MCP**; optional **Pi** chat

## Install

```bash
cd /path/to/auto-experiment-agentic
python3 -m pip install -e .
# optional MCP / tests
python3 -m pip install -e ".[mcp,dev]"
# optional Pi surface
cd pi && npm install --ignore-scripts && cd ..
```

Without install, wrappers set `PYTHONPATH` to `src/`:

```bash
./scripts/aea.sh skills
```

## Environment

| Variable | Purpose |
|----------|---------|
| `AEA_LLM_BASE_URL` / `OPENAI_BASE_URL` | LLM HTTP base |
| `AEA_LLM_API_KEY` / `OPENAI_API_KEY` | API key |
| `AEA_LLM_MODEL` / `PI_MODEL` | Model id |
| `AEA_LLM_PROVIDER` / `PI_PROVIDER` | Pi provider name |
| `GTT_WORKSPACE` | Only for GTT adapter |
| `CURSOR_CANVAS_DIR` | Optional `.canvas.tsx` output dir |
| `AEA_PI_TIMEOUT_SEC` | Pi patrol timeout (default 600) |

## CLI flow

```bash
./scripts/aea.sh plan start --text "监督 examples/toy_project，提高 score，每 10 分钟看一次"
./scripts/aea.sh plan revise --session <id> --text "改成每 5 分钟"
./scripts/aea.sh plan approve --session <id>
./scripts/aea.sh run tick --session <id>
./scripts/aea.sh run start --session <id> --foreground --no-pi
./scripts/aea.sh report --session <id>
```

Upload example:

```bash
./scripts/aea.sh plan start --skill upload \
  --text "每小时把 /tmp/aea_demo.txt 上传到 records/_upload_mock_dest/ ，用本地 mock"
```

## MCP (Codex / Cursor)

```json
{
  "mcpServers": {
    "aea": {
      "command": "python3",
      "args": ["-m", "aea.mcp_server"],
      "cwd": "/path/to/auto-experiment-agentic",
      "env": {
        "PYTHONPATH": "/path/to/auto-experiment-agentic/src"
      }
    }
  }
}
```

Or after `pip install -e .`, omit `PYTHONPATH`.

## Without Codex — Pi window

```bash
./scripts/pi.sh
```

## Classic layout note

Package code lives in `src/aea/`. `python/src` is a **symlink** kept so already-running legacy patrol scripts that set `PYTHONPATH=.../python/src` continue to resolve.

## Legacy campaigns

`./scripts/run.sh campaigns/<name>.yaml` still works for Experiment-skill style ops.
