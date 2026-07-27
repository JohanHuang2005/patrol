# CIFAR-100 WideResNet（AEA 长训监督任务）

用经典 **CIFAR-100 + WideResNet-28-10（200 epoch）** 测 AEA：单次 baseline 通常要 **数小时**，适合挂定时器让 Pi 周期性观察 / 跑完后改 whitelist 再开新 run。

| | |
|--|--|
| 项目 | `examples/cifar100_resnet/` |
| Campaign | `campaigns/cifar100_resnet.yaml` |
| 主指标 | `val_acc`（越高越好） |
| 启动 | **`./scripts/run.sh campaigns/cifar100_resnet.yaml`**（唯一入口） |

MNIST 太短，不适合当「监督」主任务；仅作秒级契约冒烟时用 `examples/mnist_cnn/`。

---

## 任务设定

| 项 | 基线 |
|----|------|
| 数据 | CIFAR-100（自动下载到 `examples/cifar100_resnet/data/`） |
| 模型 | WideResNet-28-10（也可探索 `resnet18` / `resnet50`） |
| 优化 | SGD + Nesterov，cosine，5 epoch warmup |
| 增广 | RandomCrop+Flip，Cutout=16 |
| epochs | **200**（完整训；勿为 demo 砍成 smoke） |
| 墙钟 | A800 上通常 **数小时 / run**（视负载与超参） |

---

## 环境与数据（先做一次）

```bash
cd examples/cifar100_resnet
./scripts/prepare_env.sh
```

会：`uv sync`（torch 2.10.0+cu128）→ 校验/下载 CIFAR-100（md5 `eb9058c3a382ffc7106e4002c42a8d85`，镜像 `dataset.bj.bcebos.com` + 本地代理）→ 解压 → 加载冒烟。

数据目录：`examples/cifar100_resnet/data/cifar-100-python/`（50k train / 10k val）。

---

## 唯一启动方式

```bash
# 在仓库根目录
./scripts/run.sh campaigns/cifar100_resnet.yaml

# 看状态 / 日志
less records/cifar100_resnet/status.md
less records/cifar100_resnet/patrol.log
screen -r aea_cifar100_resnet   # SCREENDIR=$HOME/.screen

# 停止
./scripts/aea.sh stop --campaign campaigns/cifar100_resnet.yaml
```

循环行为（`aea start`）：

```text
loop:
  ops tick（刷 metrics / 填空闲 GPU / 启动队列）
  唤醒 Pi（忙则 SKIPPED）
  sleep patrol.interval_sec
```

不要用单独的 `aea tick` 当启动方式——那只做运维、不唤醒 Pi。

---

## 可探索超参

| 键 | 基线 | 说明 |
|----|------|------|
| `lr` | `0.1` | SGD 经典起点 |
| `batch_size` | `128` | |
| `epochs` | `200` | 探索时可 150–300 |
| `weight_decay` | `5e-4` | |
| `momentum` | `0.9` | |
| `dropout` | `0.3` | WRN drop |
| `width` / `depth` | `10` / `28` | WRN 结构 |
| `model` | `wrn` | `wrn` \| `resnet18` \| `resnet50` |
| `optimizer` | `sgd` | `sgd` \| `adam`（Adam 需更小 lr） |
| `scheduler` | `cosine` | `cosine` \| `step` \| `none` |
| `warmup_epochs` | `5` | |
| `aug_level` | `1` | `0` 弱 / `1` 标准 / `2` AutoAugment |
| `cutout` | `16` | `0` 关闭 |
| `mixup` | `0` | alpha，如 `0.2` |
| `label_smoothing` | `0` | |
| `grad_clip` | `0` | |

---

## 产出

- Campaign：`records/cifar100_resnet/`（`status.md` / `llm_chat.log` / `patrol.log`）
- 每次 run：`examples/cifar100_resnet/runs/<run_id>/metrics.jsonl`（每 epoch `val_acc` / loss / lr）
