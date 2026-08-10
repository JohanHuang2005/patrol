---
name: upload
description: >
  Periodically upload a local file with CRUP resumable chunks (or legacy
  mock/copy/scp), verify checksum, and adjust patrol interval from success/failure.
---

# Upload skill

> 用户总入口：[../../../README.md](../../../README.md) · 操作说明：[docs/UPLOAD_CRUP.md](../../../docs/UPLOAD_CRUP.md)  
> 外层三意图：[`.cursor/skills/patrol-caller`](../../../.cursor/skills/patrol-caller/SKILL.md)

Executable plugin: `src/patrol/skills/upload/skill.py`

Protocol: **CRUP** (Chunked Reliable Upload Protocol) in `protocol.py` + `transport.py`.

外层入口：`.cursor/skills/patrol-caller`（start / report / stop）。可执行配置写入 `session.json` 的 `draft_spec`/`spec.upload`。日常看 `report.md`。

## Modes

| mode | 行为 |
|------|------|
| `resumable` | CRUP 分块 + 累计 ACK + 断点续传（默认用于远端 dest / NL 含续传·断点·大文件） |
| `mock` / `copy` | 整文件本地拷贝（兼容冒烟） |
| `scp` | 整文件 `scp`（对照基线，无续传） |

`resumable` + 本地路径 → `LocalTransport`；`user@host:path` → `SshTransport`（系统 `ssh` + 远端 **python3 seek+write** / `sha256sum` / `truncate` / `mv`）。

**远端要求**：Linux / macOS 类 Unix OpenSSH，具备 `python3`、`sha256sum`、`truncate`。Windows OpenSSH 目标当前不支持。

## Plan fields to review

- `src`, `dest`, `mode` (`resumable`\|`mock`\|`copy`\|`scp`)
- `chunk_size`（默认 4MiB）、`window`（默认 2，Go-Back-N）
- `ssh_port` / `ssh_opts` / `ssh_identity=/path/to/key`（反向隧道常见：`ssh_port=2222`）
- CRUP 运行时：`phase`, `acked_bytes`, `file_size`, `file_sha256`, `stats`
- schedule interval（`session.json` → `schedule`）

## Reverse tunnel (server → laptop)

当服务器无法直连笔记本时，在笔记本上开反向隧道（Host 用你的 SSH 跳板别名，勿写死内网 IP）：

```bash
ssh -N -R 2222:127.0.0.1:22 YOUR_JUMP_HOST
```

服务器验收：

```bash
ssh -p 2222 -i ~/.ssh/id_ed25519_crup -o BatchMode=yes USER@127.0.0.1 'echo ok'
```

NL 示例（Unix 远端路径）：

```text
每 20 秒把 /path/to/model.pt 断点续传到 USER@127.0.0.1:/tmp/incoming/model.pt resumable ssh_port=2222 ssh_identity=~/.ssh/id_ed25519_crup
```

## Triggers

- `upload_ok` — `phase=done` / `last_status=ok` → interval ×1.5
- `upload_failed` — error / verify_failed / src_missing → interval ×0.5

传输中 `last_status=transferring` 不调整间隔。

## Ops helpers（本 skill 内，勿放进 scripts/）

```bash
python -m patrol.skills.upload.eval_session records/<session_id>
python -m patrol.skills.upload.fault_inject --interval 15-45 --mode kill-ssh-child --duration 600
python -m patrol.skills.upload.e2e_local   # localhost SSH 对照（需密钥）
```

说明见 `docs/UPLOAD_CRUP.md`。
