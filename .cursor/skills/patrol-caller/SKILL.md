---
name: patrol-caller
description: >
  Outer Caller Skill for patrol. Use when a human asks in natural language to
  start, report on, or stop a supervised experiment / download session via
  Cursor, Codex, or Claude. Maps human intent to three commands only:
  start, report, stop. Supports customer skills via --skill / --skill-path.
  Do not expose the full patrol CLI tree to the human.
---

# patrol Caller（外层三意图）

> 给人看的总说明在仓库根 [README.md](../../../README.md)；装机 [docs/DEPLOY.md](../../../docs/DEPLOY.md)；客户 skill [docs/CONTRIBUTING.md](../../../docs/CONTRIBUTING.md)。

## 调用链

```
Human（自然语言）
  → Cursor / Codex / Claude（本 skill）
    → 本仓库 patrol（含 scripts/patrol.sh）
```

人只对你说话；你按本 skill 操作。内层巡逻 / enqueue 由 daemon + `patrol-ops` 负责，**不要**把完整子命令面暴露给人。

## 仓库与入口

- patrol 根目录：**包含本 skill 的仓库根**（含 `scripts/patrol.sh`、`src/patrol/`、`records/`）。本机通常为 `~/projects/patrol`。
- 推荐调用：`./scripts/patrol.sh …`（工作目录设为仓库根）。
- 薄别名：

| 意图 | 口语 | CLI |
|------|------|-----|
| `start` | 开任务 | `patrol supervise start --text "…"` |
| `report` | 出报告 / 查进度 | `patrol supervise report [--session ID]` |
| `stop` | 停 | `patrol supervise stop [--session ID]` |

客户自有 skill：

```bash
./scripts/patrol.sh --skill-path /path/to/skill_root skills
./scripts/patrol.sh supervise start --skill <name> --skill-path /path/to/skill_root --text "…"
```

也可设 `PATROL_SKILL_PATHS` 或把 skill 包放到 `~/.patrol/skills/<name>/`。

## 何时用哪个意图

1. **start** — 开监督任务 / 实验探索 / 周期性上传；可指定客户 skill。
2. **report** — 看进度与结果（以 `report.md` 为准）。
3. **stop** — 停下当前监督任务 / daemon。

禁止：外层轮询 `run tick --pi`；长跑必须 daemon。

## start 流程（必须停给人审）

1. **只读探库（approve 前）**：阅读目标项目的 `patrol.project.yaml`、launch / overrides 如何接入、指标字段；需要时扫训练入口。**禁止**改文件、跑训练、写 `runs/`。
2. 解析用户意图：是否指定 **skill 名**、**project**、要优化的 **指标列表**（第一个作 primary，其余 secondary）。
3. 规范化扩写 brief（写入探库结论与具体 whitelist 子集；勿默认甩全表白名单）。
4. 调用：
   ```bash
   ./scripts/patrol.sh supervise start --text "<扩写后的 brief>" \
     [--skill NAME] [--skill-path DIR] [--project-root PATH] [--records-mode normal|debug]
   ```
5. 解析 JSON：记下 `session_id`，设 `PATROL_ACTIVE_SESSION=<session_id>`。
6. **给人看的计划要短**：优先展示 `plan_summary` / `review_required`（skill 来源、project、主/次指标、whitelist、seed、gpus）+ 一两句探库依据。**不要**整页粘贴 `plan_md` 或 raw json（debug 才会返回完整 `plan_md`）。
7. 人确认前：**不要**加 `--approve`。确认后：
   ```bash
   ./scripts/patrol.sh supervise start --text "<同一 brief 或修订后>" --skill NAME --approve --daemon
   ```
   或：`plan approve` + `run start`。
8. 告诉人：任务已在后台跑；查进度用 report；停止用 stop。普通用户只需看报告，不必打开 `session.json` / `journal.jsonl`（排障再用 `--records-mode debug`）。

能力边界：探索 = 白名单内 enqueue，非经典 HPO；失败 run 不会自动同配置重跑。

## report

```bash
./scripts/patrol.sh supervise report --session "$PATROL_ACTIVE_SESSION"
```

用人话总结 `report_preview` / `report.md`：状态、指标、关键 trial。不要让人去翻 `debug/` 或 JSON。

## stop

```bash
./scripts/patrol.sh supervise stop --session "$PATROL_ACTIVE_SESSION"
```

## Session 句柄

- `start` 返回的 `session_id` 记在对话内；优先 `export PATROL_ACTIVE_SESSION=…`。
- `report` / `stop` 的 `--session` 可省略（若已设环境变量）。

## records（用户认知）

- **normal**：用户面主要是 `report.md`；引擎内部仍有 `session.json` / `runtime.json`。
- **debug**：额外有 `journal.jsonl`、`debug/` 审计。

## 安装到用户级 skill

```bash
ln -sfn "$(pwd)/.cursor/skills/patrol-caller" ~/.cursor/skills/patrol-caller
ln -sfn "$(pwd)/.cursor/skills/patrol-caller" ~/.codex/skills/patrol-caller
```

源文件以仓库内 `.cursor/skills/patrol-caller/` 为准。

## 不做的事

- 不把 `enqueue` / `schedule` / `attach` / 完整 `plan/*` `run/*` 教给人当日常入口。
- 不在巡逻上下文递归 `tick --pi`。
- 不跳过人审字段直接 `--approve`（除非用户明确「按此批准并启动」）。
- 不把 records 里的 JSON 当作用户界面。
