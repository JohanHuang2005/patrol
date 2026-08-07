# Docs

| 文档 | 内容 |
|------|------|
| [DEPLOY.md](DEPLOY.md) | 安装、supervise/Pi/CLI 流程、GPU 策略、resume/attach |
| [CONTRACT.md](CONTRACT.md) | 实验项目 `patrol.project.yaml` 契约 |
| [ARCHITECTURE.md](ARCHITECTURE.md) | 架构图、分层、guardrails、审计链 |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | await_gpu、Pi 超时、enqueue 拒绝等 |
| [UPLOAD_CRUP.md](UPLOAD_CRUP.md) | CRUP 断点续传操作说明 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 贡献与 skill 规范 |
| [CHANGELOG.md](CHANGELOG.md) | 版本记录 |
| [SECURITY.md](SECURITY.md) | 安全报告 |
| [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) | 行为准则 |
| [templates/](templates/) | NL 任务模板 |

**术语**：一次**监督任务** = 一个 session（`records/<session_id>/`）。

**外层调用**：仓库 [`.cursor/skills/patrol-caller`](../.cursor/skills/patrol-caller/SKILL.md)（start / report / stop）。  
**内层 Pi**：[`.pi/skills/patrol-ops`](../.pi/skills/patrol-ops/SKILL.md)。  
落盘 SSOT：`session.json` + `runtime.json` + `journal.jsonl`（按需 `report.md`）。
