---
name: patrol-caller
description: >
  Outer Caller Skill for patrol. Use when a human asks in natural language to
  start, report on, or stop a supervised experiment / upload session via
  Cursor, Codex, or Claude. Maps human intent to three commands only:
  start, report, stop. Do not expose the full patrol CLI tree to the human.
---

# patrol Caller（外层三意图）

## 调用链

```
Human（自然语言）
  → Cursor / Codex / Claude（本 skill）
    → 本仓库 patrol（含 scripts/patrol.sh）
```

人只对你说话；你按本 skill 操作。内层巡逻 / enqueue 由 daemon + `patrol-ops` 负责，**不要**把完整子命令面暴露给人。

## 仓库与入口

- patrol 根目录：**包含本 skill 的仓库根**（含 `scripts/patrol.sh`、`src/patrol/`、`records/`）。
- 推荐调用：`./scripts/patrol.sh …`（工作目录设为仓库根）。
- 薄别名：

| 意图 | 口语 | CLI |
|------|------|-----|
| `start` | 开任务 | `patrol supervise start --text "…"` |
| `report` | 出报告 / 查进度 | `patrol supervise report [--session ID]` |
| `stop` | 停 | `patrol supervise stop [--session ID]` |

也可用底层：`plan start` → 人审 → `plan approve` → `run start`；`report`；`run stop`。

## 何时用哪个意图

1. **start** — 开监督任务 / 实验探索 / 周期性上传。
2. **report** — 看进度、结果、指标与配置变化。
3. **stop** — 停下当前监督任务 / daemon。

禁止：外层轮询 `run tick --pi`；长跑必须 daemon。

## start 流程（必须停给人审）

1. 从用户自然语言**规范化扩写** brief（补全项目、指标方向、白名单线索、时长/GPU 等；不确定处标出）。
2. 调用：
   ```bash
   ./scripts/patrol.sh supervise start --text "<扩写后的 brief>" [--project-root PATH] [--records-mode normal|debug]
   ```
3. 解析 JSON：记下 `session_id`，设 `PATROL_ACTIVE_SESSION=<session_id>`。
4. **必须展示并等待人确认**（来自 `review_required` / `plan_md`）：
   - `project_root`
   - `objective`（primary_metric + higher_is_better）
   - `whitelist`
   - `seed`
   - `gpus`（空 = 本用户可用空闲卡池）
5. 人确认前：**不要**加 `--approve`。若需改字段，用 `plan revise` 或带着修订 brief 重新 start。确认后：
   ```bash
   ./scripts/patrol.sh supervise start --text "<同一 brief 或修订后>" --approve --daemon
   ```
   若 session 已存在：
   ```bash
   ./scripts/patrol.sh plan approve --session "$PATROL_ACTIVE_SESSION"
   ./scripts/patrol.sh run start --session "$PATROL_ACTIVE_SESSION"
   ```
6. 告诉人：任务已在后台跑；查进度用 report；停止用 stop。

能力边界（如实告知）：探索 = 白名单内 `patrol_enqueue`，非经典 HPO；失败 run 不会自动同配置重跑。

## report

```bash
./scripts/patrol.sh supervise report --session "$PATROL_ACTIVE_SESSION"
```

用人话总结 `report.md` / `report_preview`：状态、runs、trial、配置变更。不要让人去翻 `debug/`。

## stop

```bash
./scripts/patrol.sh supervise stop --session "$PATROL_ACTIVE_SESSION"
```

## Session 句柄

- `start` 返回的 `session_id` 记在对话内；优先 `export PATROL_ACTIVE_SESSION=…`。
- `report` / `stop` 的 `--session` 可省略（若已设环境变量）。

## records 布局（只读认知）

- `session.json` — brief / intent / draft_spec / 批准后 `spec` / schedule
- `runtime.json` — Engine 热状态
- `journal.jsonl` — lifecycle / trial / run_progress / think / spec_revise
- `report.md` — 按需生成

Debug：`records_mode=debug` 或 `PATROL_RECORDS_MODE=debug` 时额外有 `debug/`。

## 安装到用户级 skill

将本目录软链到用户 skills（本机已推荐）：

```bash
ln -sfn "$(pwd)/.cursor/skills/patrol-caller" ~/.cursor/skills/patrol-caller
ln -sfn "$(pwd)/.cursor/skills/patrol-caller" ~/.codex/skills/patrol-caller
```

本机仓库根：`~/projects/patrol`（旧路径 `~/projects/auto-experiment-agentic` 若存在应为指向本目录的软链）。  
源文件以仓库内 `.cursor/skills/patrol-caller/` 为准。

## 不做的事

- 不把 `enqueue` / `schedule` / `attach` / 完整 `plan/*` `run/*` 教给人当日常入口。
- 不在巡逻上下文递归 `tick --pi`。
- 不跳过人审字段直接 `--approve`（除非用户明确「按此批准并启动」）。
