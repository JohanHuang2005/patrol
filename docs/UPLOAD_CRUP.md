# CRUP 可断点续传上传 — 操作说明

> 用户总入口：[../README.md](../README.md) · 装机：[DEPLOY.md](DEPLOY.md) · skill 说明：[../src/patrol/skills/upload/SKILL.md](../src/patrol/skills/upload/SKILL.md)

聊天里可说：「用 upload skill 把某大文件续传到某主机」。日常进度看 `report.md`。

## 协议摘要

**CRUP**（Chunked Reliable Upload Protocol）是 upload skill 的 `mode=resumable` 实现：

- 固定大小 chunk + 累计 ACK（`acked_bytes`）
- 每 tick 发送最多 `window` 个 chunk（Go-Back-N）
- 状态落在 `session.json` 的 `spec.upload`，不依赖长连接
- 失败 → `upload_failed` → 巡检间隔 ×0.5；完成 → `upload_ok` → ×1.5

实现：`src/patrol/skills/upload/{protocol,transport,skill}.py`。

远端传输：`ssh` + 远端 **python3** seek+write、`sha256sum`、`truncate`、`mv`。  
**仅支持 Linux/macOS 类 Unix OpenSSH 远端**（Windows OpenSSH 不具备上述工具链）。

## 前置：本机 ↔ 服务器连通

不要直连不稳定的内网 IP。本机 SSH 应走你已配置的跳板别名（`~/.ssh/config` 中的 `Host`）。

### 方式 A — 本机拉取（只要文件、不要 patrol 监测）

在笔记本上直接 `scp YOUR_JUMP_HOST:/path/to/model.pt ./`。  
这条链路不经过服务器上的 `patrol supervise`，无法用 upload skill 做进度/失败加速/report。

### 方式 B — 反向隧道 + 服务器 CRUP 推送（要用 patrol 监测时）

在笔记本上（窗口保持不关）：

```bash
ssh -N -R 2222:127.0.0.1:22 YOUR_JUMP_HOST
```

服务器验收：

```bash
ssh -p 2222 -i ~/.ssh/id_ed25519_crup -o BatchMode=yes USER@127.0.0.1 "echo ok && mkdir -p /tmp/incoming"
```

需保证服务器公钥已在笔记本 `authorized_keys`，且笔记本 OpenSSH Server 在跑，远端为 Unix 工具链。

## 层 0 — 单测

```bash
pytest -q tests/test_upload_crup.py tests/test_plan_smoke.py::test_plan_upload_flow
```

## 层 1 — 本地 mock daemon

```bash
dd if=/dev/urandom of=/tmp/patrol_big.bin bs=1M count=64
./scripts/patrol.sh supervise start --skills upload --no-pi \
  --text "每 10 秒把 /tmp/patrol_big.bin 断点续传到 records/_upload_mock_dest/patrol_big.bin ，本地 mock resumable chunk_size=1048576 window=2" \
  --approve --daemon

./scripts/patrol.sh supervise report --session "$PATROL_ACTIVE_SESSION"
python -m patrol.skills.upload.eval_session "records/$PATROL_ACTIVE_SESSION"
./scripts/patrol.sh supervise stop --session "$PATROL_ACTIVE_SESSION"
```

## 层 2 — SSH 真链路 + 故障注入

1. 开反向隧道并验收（见「方式 B」）。
2. 准备源文件。
3. 启动 CRUP session：

```bash
./scripts/patrol.sh supervise start --skills upload --no-pi \
  --text "每 20 秒把 /path/to/model.pt 断点续传到 USER@127.0.0.1:/tmp/incoming/model.pt resumable ssh_port=2222 ssh_identity=~/.ssh/id_ed25519_crup chunk_size=4194304 window=2" \
  --approve --daemon
export SID="$PATROL_ACTIVE_SESSION"
```

4. 另开终端注入故障（杀传输中的 ssh/python3 写进程或 scp）：

```bash
python -m patrol.skills.upload.fault_inject --interval 15-45 --mode kill-ssh-child --duration 600
```

5. 评估与停止：

```bash
python -m patrol.skills.upload.eval_session "records/$SID"
./scripts/patrol.sh supervise report --session "$SID"
./scripts/patrol.sh supervise stop --session "$SID"
```

### scp 对照

同一故障注入下再跑一趟（NL 含 `scp`，不要写续传）：

```bash
./scripts/patrol.sh supervise start --skills upload --no-pi \
  --text "每 20 秒把 /tmp/patrol_big.bin 用 scp 上传到 USER@127.0.0.1:/tmp/incoming/patrol_big_scp.bin ssh_port=2222" \
  --approve --daemon
```

预期：CRUP 的 `retransmit_ratio < 1` 且最终 `integrity_ok`；scp 更易反复整文件失败或重传代价更高。

## 评估字段

`python -m patrol.skills.upload.eval_session` 写入 `records/<id>/result_summary.json`：

| 字段 | 含义 |
|------|------|
| `integrity_ok` | 校验通过 |
| `delivery_success` | `phase=done` |
| `retransmit_ratio` | `retransmit_bytes / file_size` |
| `schedule_adapted` | 出现过 `upload_failed` 缩短间隔 |
| `ack_monotonic` | ACK 历史不回退 |
| `pass` | 综合是否达标 |

## localhost SSH 自测

```bash
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519_crup -N ''
cat ~/.ssh/id_ed25519_crup.pub >> ~/.ssh/authorized_keys
ssh -i ~/.ssh/id_ed25519_crup "$USER@127.0.0.1" 'echo ok'

# 可选一体对照（CRUP vs scp + fault inject）
python -m patrol.skills.upload.e2e_local
```
