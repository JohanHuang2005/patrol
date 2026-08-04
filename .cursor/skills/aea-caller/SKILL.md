---
name: aea-caller
description: >
  Outer Caller Skill for Auto-Experiment Agentic (AEA). Use when a human asks in natural
  language to start, report on, or stop an AEA supervised experiment / upload session via
  Cursor, Codex, or Claude. Maps human intent to three commands only: start, report, stop.
  Do not expose the full AEA CLI tree to the human.
---

# AEA Caller（外层三意图）

## 调用链

```
Human（自然语言）
  → Cursor / Codex / Claude（本 skill）
    → projects/auto-experiment-agentic（AEA）
```

人只对你说话；你按本 skill 操作本仓库 AEA。内层 patrol / enqueue 由 daemon + `aea-ops` 负责，**不要**把完整子命令面暴露给人。

## 仓库与入口

- AEA 根目录：本 skill 所在仓库的上级（含 `scripts/aea.sh`、`src/aea/`、`records/`）。
- 推荐调用：`./scripts/aea.sh …`（工作目录设为 AEA 根）。
- 薄别名（优先用）：

| 意图 | 口语 | CLI |
|------|------|-----|
| `start` | 开任务 | `aea supervise start --text "…"` |
| `report` | 出报告 / 查进度 | `aea supervise report [--session ID]` |
| `stop` | 停 | `aea supervise stop [--session ID]` |

也可用底层：`plan start` → 人审 → `plan approve` → `run start`；`report`；`run stop`。

## 何时用哪个意图

1. **start** — 用户要开监督任务 / 开实验 / 开始自动调参 / 周期性上传。
2. **report** — 用户要看进度、已有结果、指标变化、配置变化、压缩思考。中途查看也用 report（无独立 status/nudge）。
3. **stop** — 用户要停下当前监督任务 / daemon。

禁止：外层轮询 `run tick --pi`；长跑必须 `run start` daemon。

## start 流程（必须停给人审）

1. 从用户自然语言**规范化扩写** brief（补全项目、指标方向、白名单线索、时长/GPU 等；不确定处标出）。
2. 调用：
   ```bash
   ./scripts/aea.sh supervise start --text "<扩写后的 brief>" [--project-root PATH] [--records-mode normal|debug]
   ```
3. 解析 JSON：记下 `session_id`，设环境变量 `AEA_ACTIVE_SESSION=<session_id>`（后续 report/stop 可省略 `--session`）。
4. **必须展示并等待人确认**这些字段（来自 `review_required` / `plan_md`）：
   - `project_root`
   - `objective`（primary_metric + higher_is_better）
   - `whitelist`
   - `seed`
   - `gpus`（空 = 本用户可用空闲卡池）
5. 人确认前：**不要**加 `--approve`。确认后：
   ```bash
   ./scripts/aea.sh supervise start --text "<同一 brief 或修订后>" --approve --daemon
   ```
   若 session 已存在，改为：
   ```bash
   ./scripts/aea.sh plan approve --session "$AEA_ACTIVE_SESSION"
   ./scripts/aea.sh run start --session "$AEA_ACTIVE_SESSION"
   ```
6. 告诉人：任务已在后台跑；查进度用 report；停止用 stop。

## report

```bash
./scripts/aea.sh supervise report --session "$AEA_ACTIVE_SESSION"
```

把 `report.md` / `report_preview` 的要点用人话总结：状态、runs 对比、trial、配置变更、压缩 think。不要让人去翻 `debug/`。

## stop

```bash
./scripts/aea.sh supervise stop --session "$AEA_ACTIVE_SESSION"
```

## Session 句柄

- `start` 返回的 `session_id` 记在对话内；优先 `export AEA_ACTIVE_SESSION=…`。
- `report` / `stop` 的 `--session` 可省略（若已设 `AEA_ACTIVE_SESSION`）。

## records 布局（只读认知）

普通模式 session 根目录主要是：

- `session.json` — brief / intent / draft_spec / 批准后 `spec` / schedule / meta
- `runtime.json` — Engine 热状态
- `journal.jsonl` — 增量 lifecycle / trial / run_progress / think / spec_revise
- `report.md` — 按需生成

Debug（创建时钉死 `records_mode=debug` 或 `AEA_RECORDS_MODE=debug`）额外有 `debug/`。

## 安装到用户级 skill（可选）

将本目录复制或软链到：

- `~/.cursor/skills/aea-caller/`
- `~/.codex/skills/aea-caller/`

源文件以仓库内 `.cursor/skills/aea-caller/` 为准。

## 不做的事

- 不把 `enqueue` / `schedule` / `attach` / `token sync` / 完整 `plan/*` `run/*` 教给人当日常入口。
- 不在 patrol 上下文递归 `tick --pi`。
- 不跳过人审字段直接 `--approve`（除非用户在本轮对话里明确「按此批准并启动」）。
