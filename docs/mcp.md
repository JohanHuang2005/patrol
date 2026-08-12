# patrol MCP

> 用户总入口：[../README.md](../README.md)。本文说明如何在 **Cursor / Codex** 里用 MCP 调用 patrol，以及实验结束后的 **drain 通知**。

## Install

```bash
cd /path/to/patrol
python3 -m pip install -e ".[mcp]"
```

Entry points:

```bash
patrol-mcp
# or
python3 -m patrol.mcp_server
```

stdio only — do not print to stdout from wrappers (breaks JSON-RPC).

## Cursor

Copy [`.cursor/mcp.json.example`](../.cursor/mcp.json.example) into project `.cursor/mcp.json` or merge into `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "patrol": {
      "command": "python3",
      "args": ["-m", "patrol.mcp_server"],
      "cwd": "/absolute/path/to/patrol",
      "env": {
        "PYTHONPATH": "src",
        "PATROL_NOTIFY_DESKTOP": "1"
      }
    }
  }
}
```

Optional: set `PATROL_NOTIFY_WEBHOOK_URL` to a Slack/飞书/自定义 webhook.

Restart MCP / reload window, then confirm tools like `patrol_supervise_start` and `patrol_notify_test` appear.

## Codex

Add the same stdio server under Codex MCP settings (command / args / cwd / env as above). Tool names are identical.

## Tools (summary)

| Group | Tools |
|-------|--------|
| Outer | `patrol_supervise_start` / `report` / `stop`, `patrol_skills` |
| Plan | `patrol_plan_start` / `revise` / `approve` / `get` |
| Run | `patrol_run_start` / `tick` / `stop` / `resume` |
| Explore | `patrol_enqueue`, `patrol_update_hardware`, `patrol_attach`, `patrol_schedule` |
| Report | `patrol_report`, `patrol_session`, `patrol_token_sync`, `patrol_records_cleanup` |
| Notify | `patrol_notify_status` / `watch` / `test` / `send`, `patrol_wait_until_drained` |

Notes:

- Prefer outer three intents for humans; do **not** outer-poll `patrol_run_tick` with `pi=true`.
- `supervise stop` / `run stop` stops the **daemon only** (in-flight GPU jobs keep running) and starts a **drain watcher**.
- Notification fires when exploration is stopped **and** no runs are `running`/`quiet` (queued leftovers after stop do not block).

## Notify CLI (same backend)

```bash
./scripts/patrol.sh notify test --message "channel check"
./scripts/patrol.sh notify status --session <id>
./scripts/patrol.sh notify watch --session <id> --background
./scripts/patrol.sh notify send --session <id>
```

Env (also in [DEPLOY.md](DEPLOY.md)):

| Variable | Default | Meaning |
|----------|---------|---------|
| `PATROL_NOTIFY_WEBHOOK_URL` | empty | POST JSON on notify |
| `PATROL_NOTIFY_DESKTOP` | `1` | `notify-send` on Linux |
| `PATROL_NOTIFY_ON_STOP` | `1` | auto watch after stop |
| `PATROL_NOTIFY_POLL_SEC` | `15` | drain poll interval |

Artifacts under `records/<session_id>/`: `notify.jsonl`, `notify_sent.json`, `notify.pid`, `notify_watch.log`.

## Smoke

1. `patrol_notify_test` → desktop and/or webhook
2. Toy session → `--approve --daemon` → `patrol_supervise_stop` → when runs finish, `patrol_notify_status` shows `already_notified`
3. Or `patrol_wait_until_drained` in chat after stop
