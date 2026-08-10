# Stub explore — 客户外部 skill 最小模板

> 回到总入口：[../../README.md](../../README.md) · 完整说明：[../../docs/CONTRIBUTING.md](../../docs/CONTRIBUTING.md)

这个目录演示：**不改 patrol 源码**，也能挂上你自己的 skill，然后说「用我的 stub-explore 监督某项目」。

## 你需要什么

```text
external_skill_stub/
  skill.py     # 必需：类名以 Skill 结尾，实现 Skill 协议
  SKILL.md     # 可选：给人 / Agent 读
```

## 安装（任选其一）

```bash
# A. 软链到用户目录（推荐）
mkdir -p ~/.patrol/skills
ln -sfn "$(pwd)/examples/external_skill_stub" ~/.patrol/skills/stub-explore

# B. 环境变量（父目录下每个含 skill.py 的子目录都会被加载）
export PATROL_SKILL_PATHS="$(pwd)/examples"

# C. 单次命令
./scripts/patrol.sh --skill-path examples skills
```

确认出现 `stub-explore`：

```bash
./scripts/patrol.sh skills | grep stub-explore
```

## 使用

聊天里：

> 用我的 stub-explore skill，监督 examples/toy_project，干跑，优化 score

或 CLI：

```bash
./scripts/patrol.sh supervise start \
  --skill stub-explore \
  --skill-path examples \
  --project-root examples/toy_project \
  --text "用我的 stub-explore skill 监督 examples/toy_project，干跑，优化 score"
```

Agent 会给出**短计划**让你确认；批准后再 `--approve --daemon`。日常看 `report.md`。

## 注意

- `--skill-path examples` 会加载 `examples/*/skill.py`；生产环境请用专用目录（如 `~/.patrol/skills/`），不要把无关示例目录一并挂上。
- 要把真实训练项目接进来，还需要项目侧满足 [CONTRACT.md](../../docs/CONTRACT.md)。
