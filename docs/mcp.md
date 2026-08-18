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
        "PATROL_NOTIFY_DESKTOP": "0",
        "PATROL_NOTIFY_ON_STOP": "1",
        "PATROL_NOTIFY_FILE": "~/.patrol/notify_inbox.jsonl",
        "PATROL_NOTIFY_TEAMS_FORMAT": "adaptive",
        "PATROL_NOTIFY_TEAMS_WEBHOOK_URL": ""
      }
    }
  }
}
```

Optional: set `PATROL_NOTIFY_TEAMS_WEBHOOK_URL` for Microsoft Teams private-chat or channel Workflows (recommended on headless servers), or `PATROL_NOTIFY_WEBHOOK_URL` for a generic endpoint.

### Microsoft Teams

**私聊（已验证）:** 在与 mentor / 同事的 **1:1 聊天** 里 → ⋯ → **Workflows** → **Send webhook alerts to a chat** → 复制 URL。

**频道:** 在频道 ⋯ → **Workflows** → **Send webhook alerts to a channel**。

默认 payload 为 Adaptive Card（`PATROL_NOTIFY_TEAMS_FORMAT=adaptive`），与上述模板要求一致。

```bash
export PATROL_NOTIFY_TEAMS_WEBHOOK_URL='https://….powerplatform.com/…/invoke?…'
# alternatives: text | messagecard
# export PATROL_NOTIFY_TEAMS_FORMAT=text
./scripts/patrol.sh notify test --message "Teams 通路测试"
```

成功时 Workflow **Run history = Succeeded**，聊天出现 `patrol · notify_test` 卡片。

#### 私聊（Send webhook alerts to a chat）注意

若 Run history 里 `Post card in a chat or channel` 报错  
`Call made for a thread which is not a ChatThread`：

这是 **聊天目标选错/无效**，不是 patrol JSON 问题（Adaptive Card 已被流程识别）。处理：

1. 在 Teams 先打开一个**真正的 1:1 私聊**（你 ↔ 同事，或你 ↔ 另一个账号；尽量避免异常的 “You / 会议线程 / 频道会话”）
2. 在该聊天窗口：⋯ → **Workflows** → 选 **Send webhook alerts to a chat**（不要用 channel 模板）
3. 创建时明确选中这个 1:1 chat，保存后复制新 webhook URL
4. 在同一聊天里给 **Workflows / Flow bot** 随便发一句，完成授权
5. 更新 `PATROL_NOTIFY_TEAMS_WEBHOOK_URL` 后再 `notify test`
6. 若仍 Failed：Edit 流程 → 打开 **Post card in a chat or channel** → 重新挑选 Chat 并 Save

公司租户有时禁止 Flow bot 给「自己↔自己」发卡片；若重建后仍是 `ChatThread` 错误，改用你和同事的 1:1，或退回频道模板。

Restart MCP / reload window, then confirm tools like `patrol_supervise_start` and `patrol_notify_test` appear.

## Codex

Add the same stdio server under Codex MCP settings (command / args / cwd / env as above). Tool names are identical.

## Tools (summary)

| Group | Tools |
|-------|--------|
| Outer | `patrol_supervise_start` / `report` / `stop`, `patrol_skills` |
| Plan | `patrol_plan_start` / `revise` / `approve` / `get` |
| Run | `patrol_run_start` / `tick` / `stop` / `resume` |
| Explore | `patrol_enqueue`, `patrol_queue_cancel`, `patrol_update_hardware`, `patrol_attach`, `patrol_schedule` |
| Report | `patrol_report`, `patrol_session`, `patrol_token_sync`, `patrol_records_cleanup` |
| Notify | `patrol_notify_status` / `watch` / `test` / `send`, `patrol_wait_until_drained` |

Notes:

- Prefer outer three intents for humans; do **not** outer-poll `patrol_run_tick` with `pi=true`.
- `supervise stop` / `run stop` stops the **daemon only** (in-flight GPU jobs keep running) and starts a **drain watcher**.
- Notification fires when exploration is stopped **and** no runs are `running`/`quiet` (queued leftovers after stop do not block) — kind `workloads_drained`.
- Hitting `max_wakeups` / `max_wall_hours` notifies **immediately** (kinds `max_wakeups` / `max_wall_hours`) even if jobs are still `running`/`quiet`.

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
| `PATROL_NOTIFY_WEBHOOK_URL` | empty | POST raw JSON（通用/自建） |
| `PATROL_NOTIFY_TEAMS_WEBHOOK_URL` | empty | Teams Workflows / Incoming Webhook |
| `PATROL_NOTIFY_TEAMS_FORMAT` | `adaptive` | `adaptive`（推荐）/ `text` / `messagecard` |
| `PATROL_NOTIFY_FILE` | `~/.patrol/notify_inbox.jsonl` | Append JSONL inbox; set `0` to disable |
| `PATROL_NOTIFY_DESKTOP` | `0` | `notify-send` (usually useless on headless servers) |
| `PATROL_NOTIFY_ON_STOP` | `1` | auto watch after stop; also notify immediately on budget stop |
| `PATROL_NOTIFY_POLL_SEC` | `15` | drain poll interval |

**Headless / 服务器推荐：** 配 `PATROL_NOTIFY_TEAMS_WEBHOOK_URL`，并用 `tail -f ~/.patrol/notify_inbox.jsonl` 看本地收件箱。桌面弹窗不是必需。

Artifacts under `records/<session_id>/`: `notify.jsonl`, `notify_sent.json`, `notify.pid`, `notify_watch.log`.

## Smoke

1. `patrol_notify_test` → Teams card and/or file inbox / generic webhook
2. Toy session → `--approve --daemon` → `patrol_supervise_stop` → when runs finish, `patrol_notify_status` shows `already_notified`
3. Or `patrol_wait_until_drained` in chat after stop
