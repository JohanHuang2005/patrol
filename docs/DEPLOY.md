# Deploy

## Install

```bash
python3 -m pip install -e .
python3 -m pip install -e ".[dev]"   # optional tests
```

## Flow（统一用 Pi）

推荐用 Pi 交互完成计划 → 批准 → 值班：

```bash
./scripts/pi.sh
# 在 Pi 里用自然语言启动，例如：
# 「监督 examples/cifar100_resnet，提高 val_acc，探索全 whitelist，每15分钟巡逻，长跑48小时」
# 「监督 examples/etth1_forecast，降低 val_mse，…」
# 「监督 examples/pendulum_world_model，提高 eval_return，…」
# Pi 工具：aea_plan_start / revise / approve / get · aea_run_tick · aea_report · aea_skills
```

也可用 CLI（调试用）：

```bash
./scripts/aea.sh plan start --text "监督 examples/toy_project，提高 score"
# 默认不固定 GPU：空 allowlist = 哪个空闲用哪个
./scripts/aea.sh plan approve --session <id>
./scripts/aea.sh run start --session <id>              # 后台 daemon，默认带 Pi patrol
./scripts/aea.sh run start --session <id> --foreground --no-pi
./scripts/aea.sh report --session <id>
```

## GPU 策略

- `gpus: []`（默认）：启动时使用**全部检测到的空闲 GPU**，不固定卡。
- `gpus: [0, 2]`：仅在指定卡中选空闲。
- `dry_launch: true`：显式干跑，不占真实 GPU。

## Layout

```
src/aea/          package (CLI, runtime, skills)
tests/
docs/             DEPLOY + CONTRACT
examples/         sample projects with aea.project.yaml
scripts/aea.sh    CLI
scripts/pi.sh     Pi chat（主交互）
.pi/ + pi/        Pi agent install
records/          runtime sessions (gitignored)
```

## Skills

- Code: `src/aea/skills/<name>/skill.py`
- Doc: `src/aea/skills/<name>/SKILL.md`
