# Docs — 按需求选读

从仓库根 [README.md](../README.md) 进来后，按角色选文档：

## 用户（监督实验）

| 文档 | 什么时候读 |
|------|------------|
| [../README.md](../README.md) | **总入口**：安装、聊天三意图、客户 skill、产物说明 |
| [DEPLOY.md](DEPLOY.md) | 装机、GPU、daemon、环境变量、records 清理 |
| [CONTRACT.md](CONTRACT.md) | 给**实验项目**加 `patrol.project.yaml`，让训练写出 `metrics.jsonl` |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | 没卡、enqueue 拒绝、Pi 超时、resume |
| [DOWNLOAD.md](DOWNLOAD.md) | 服务器文件拉到本地桌面（scp / mock） |
| [templates/](templates/) | 长任务自然语言模板（cifar / etth1 / pendulum / occupancy） |

**外层聊天**：仓库 [`.cursor/skills/patrol-caller`](../.cursor/skills/patrol-caller/SKILL.md)（start / report / stop）。  
你日常只看 **`report.md`**；JSON 是引擎内部状态。

## 客户（写自己的 skill）

| 文档 | 什么时候读 |
|------|------------|
| [CONTRIBUTING.md](CONTRIBUTING.md) § Customer / external skills | 目录形态、`PATROL_SKILL_PATHS`、`--skill` |
| [../examples/external_skill_stub/](../examples/external_skill_stub/) | 可运行的最小插件模板 |
| [../src/patrol/skills/experiment/SKILL.md](../src/patrol/skills/experiment/SKILL.md) | 内置实验 skill 行为参考 |
| [../src/patrol/skills/download/SKILL.md](../src/patrol/skills/download/SKILL.md) | 内置下载 skill 参考 |

话术示例：「用我的 `occ-tune` skill 监督某项目，优化指标 a、b、c」。

## 贡献者 / 架构

| 文档 | 什么时候读 |
|------|------------|
| [ARCHITECTURE.md](ARCHITECTURE.md) | 分层、guardrails、审计链、skill 多根发现 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 给本仓库加内置 skill、改 CLI/records 时要同步哪些文件 |
| [CHANGELOG.md](CHANGELOG.md) | 版本记录 |
| [SECURITY.md](SECURITY.md) / [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) | 安全与行为准则 |

**内层 Pi**：[`.pi/skills/patrol-ops`](../.pi/skills/patrol-ops/SKILL.md)。

## 术语

一次**监督任务** = 一个 session（`records/<session_id>/`）。  
用户主产物：`report.md`。引擎 SSOT：`session.json` + `runtime.json`（debug 另有完整 `journal.jsonl` / `debug/`）。
