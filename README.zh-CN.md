# patrol

[![CI](https://github.com/JohanHuang2005/patrol/actions/workflows/ci.yml/badge.svg)](https://github.com/JohanHuang2005/patrol/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)

[English](README.md) | **中文**

在 Cursor / Codex / Claude 里用自然语言开监督任务：说明要盯哪个实验、优化什么指标 → Agent 起草**短计划** → 你确认 → 后台周期监测，并在白名单内探索配置。

外层只需三句话：**开始 / 出报告 / 停下**。

> GitHub：[JohanHuang2005/patrol](https://github.com/JohanHuang2005/patrol) · **不发布 PyPI** · 安装用 `pip install -e .` · MIT

---

## 我该读哪份文档？

先读本页，再按需求跳转：

| 你想… | 去这里 |
|--------|--------|
| **5 分钟跑通**（玩具项目干跑） | 下方 [快速开始](#快速开始) |
| **把我的训练项目接上 patrol** | [docs/CONTRACT.md](docs/CONTRACT.md)（`patrol.project.yaml` + metrics） |
| **安装、GPU、daemon、环境变量** | [docs/DEPLOY.md](docs/DEPLOY.md) |
| **用我自己写的 skill** | [接上客户自有 skill](#接上客户自有-skill) → [examples/external_skill_stub](examples/external_skill_stub/) → [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) |
| **把服务器文件下到桌面** | [docs/DOWNLOAD.md](docs/DOWNLOAD.md) |
| **卡住了 / enqueue 被拒 / 没 GPU** | [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) |
| **长任务怎么跟 Agent 说话** | [docs/templates/](docs/templates/) |
| **任务结束后可选回灌到 Codex** | [docs/CODEX_BRIDGE.md](docs/CODEX_BRIDGE.md) |
| **搞懂内部怎么分层** | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| **给本仓库提 PR / 加内置 skill** | [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) |
| **文档总索引** | [docs/README.md](docs/README.md) |

日常你只需要看 **报告**（`report.md`）。排障再开 `--records-mode debug`。

---

## 快速开始

### 1. 安装

```bash
git clone https://github.com/JohanHuang2005/patrol.git
cd patrol
python3 -m pip install -e ".[dev]"
ln -sfn "$(pwd)/.cursor/skills/patrol-caller" ~/.cursor/skills/patrol-caller
ln -sfn "$(pwd)/.cursor/skills/patrol-caller" ~/.codex/skills/patrol-caller
```

可选内层 Pi（Node ≥ 22）：`cd pi && npm install && cd ..`，再复制 `.pi/agent/models.example.json` → `models.json`（及 `trust`）。细节见 [DEPLOY.md](docs/DEPLOY.md)。

### 2. 聊天（推荐）

1. 打开 Cursor / Codex / Claude，例如说：  
   「监督 `examples/toy_project`，干跑，提高 score」
2. Agent 会**只读**看一眼项目，再给出**短计划**（项目、指标、白名单、seed、GPU…）让你确认。
3. 你说可以后，Agent `--approve --daemon`。
4. 「出报告」→ 看进度；「停」→ 结束。

能力边界：探索 = 白名单内 `enqueue`（不是 Optuna/网格搜索）；失败不会自动同配置重跑。

### 3. CLI 冒烟（无 Pi）

```bash
./scripts/patrol.sh supervise start --text "监督 examples/toy_project，干跑，提高 score"
# 确认短计划后：
./scripts/patrol.sh supervise start --text "…" --approve --daemon
./scripts/patrol.sh supervise report --session <id>
./scripts/patrol.sh supervise stop --session <id>
```

完整 CLI 见 [DEPLOY.md](docs/DEPLOY.md) / [ARCHITECTURE.md](docs/ARCHITECTURE.md)——日常不必碰。

---

## 接上客户自有 skill

内置 `experiment` / `download` 是参考实现。你也可以挂自己的 skill（目录里有 `skill.py`），然后说：

> 用我的 `my-tune` skill，监督 `/path/to/project`，优化 `score`、`val_acc`

```bash
# 方式 A：用户目录
mkdir -p ~/.patrol/skills
ln -sfn /path/to/my-tune ~/.patrol/skills/my-tune

# 方式 B：环境变量（多个根用 : 分隔）
export PATROL_SKILL_PATHS=$HOME/my-skills

# 方式 C：单次命令
./scripts/patrol.sh --skill-path /path/to/parent skills
./scripts/patrol.sh supervise start \
  --skill my-tune --skill-path /path/to/parent \
  --text "用我的 my-tune 监督 … 优化 a,b,c"
```

最小模板：[examples/external_skill_stub](examples/external_skill_stub/)。协议与发布说明：[docs/CONTRIBUTING.md](docs/CONTRIBUTING.md)。

多指标时：第一个作主指标（排序用），其余进 `secondary_metrics`（报告里展示）。

需要独立 Agent 工具的外部 Skill 可以直接选择隔离执行模式，不增加新的 CLI。Patrol 只冻结并加载
该可信 Skill 的 `SKILL.md` 和可选 `pi/index.ts`；详见
[贡献指南](docs/CONTRIBUTING.md#optional-isolated-agent-execution)。

`stop` 与 Skill 变更动作串行：等待已开始的动作结束，并阻止新动作，直到显式 resume。
旧 daemon 尚在退出时，resume 会拒绝启动。

可选：把平时的 `codex` 换成 `patrol-codex`，对应的 Patrol Session 就能回到这个已打开的
对话。例如 `patrol-codex -C /workspace`；不传 `-p` 时，Codex 继续使用原来的默认 profile。
原 TUI 参数保持不变。每个命令都会拥有独立的本地 App Server 和连接身份，同时打开多个
窗口也不会互相串线。详见
[Codex Bridge](docs/CODEX_BRIDGE.md)。

---

## 应用场景（示例项目）

| 场景 | 去哪 | 说明 |
|------|------|------|
| 冒烟 | `examples/toy_project` | 干跑 plan → approve → tick |
| 图像分类 | `examples/cifar100_resnet` | 提高 `val_acc` |
| MNIST | `examples/mnist_cnn` | 小型 CNN 基线 |
| 时序 | `examples/etth1_forecast` | 降低 `val_mse` |
| 世界模型 | `examples/pendulum_world_model` | 白名单探索 |
| 外部 skill 模板 | `examples/external_skill_stub` | 客户插件最小样例 |
| 服务器→桌面 | `download` skill | [DOWNLOAD.md](docs/DOWNLOAD.md) |

把你自己的实验接进来：先满足 [CONTRACT.md](docs/CONTRACT.md)。

---

## 你日常会碰到的产物

一次监督 = 一个 `records/<session_id>/`：

| 你需要看的 | 说明 |
|------------|------|
| **`report.md`** | 进度与结果（`supervise report`） |
| 短计划 / 口语摘要 | Agent 在聊天里展示，确认后再批准 |

| 引擎内部（一般不用翻） | 说明 |
|------------------------|------|
| `session.json` / `runtime.json` | 状态机，保证 daemon 能跑 |
| `journal.jsonl` | normal 仅少量 `trial`/`spec_revise`；完整审计用 `--records-mode debug` |
| `debug/` | 仅 debug 模式 |

---

## 仓库地图（给好奇的人）

| 路径 | 作用 |
|------|------|
| `src/patrol/` | 核心包 + 内置 skills |
| `examples/` | 示例实验与外部 skill 模板 |
| `docs/` | 按主题的说明（从 [docs/README.md](docs/README.md) 进） |
| `.cursor/skills/patrol-caller` | 外层聊天三意图 |
| `.pi/` / `pi/` | 可选内层 Pi |
| `scripts/patrol.sh` / `pi.sh` | 仅这两个脚本入口 |
| `patrol-codex` | 可选的可回灌 Codex TUI，自带独立 App Server 和 Bridge |
| `records/` | 运行时（gitignore） |

```bash
./scripts/patrol.sh skills   # 列出已发现的 skill（含外部）
```

---

## 下一步

- 部署与运维细节 → [docs/DEPLOY.md](docs/DEPLOY.md)  
- 契约与 overrides 怎么接到训练脚本 → [docs/CONTRACT.md](docs/CONTRACT.md)  
- 排障 → [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)  
- 贡献 / 安全 → [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) · [docs/SECURITY.md](docs/SECURITY.md) · [docs/CHANGELOG.md](docs/CHANGELOG.md)
