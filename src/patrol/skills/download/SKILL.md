# Download skill

> 用户总入口：[../../../README.md](../../../README.md) · 操作说明：[docs/DOWNLOAD.md](../../../docs/DOWNLOAD.md)  
> 外层三意图：[`.cursor/skills/patrol-caller`](../../../.cursor/skills/patrol-caller/SKILL.md)

Executable plugin: `src/patrol/skills/download/skill.py`

把**服务器工作区**上的文件拉到**本地桌面可达端点**（整文件 `scp`）。小文件也可直接用 **Cursor 拖拽/Download**，不必开监督 session。

## Modes

| mode | 行为 |
|------|------|
| `scp` | `scp` 整文件到 `user@host:path`（常见：笔记本反向隧道后的 `127.0.0.1:2222`） |
| `mock` / `copy` | 仅在服务器内拷贝，冒烟用（**不**等于已到笔记本桌面） |
| `watch` | **不传输**；读 `/proc` 里打开 `src` 的进程 **fd 偏移** 作为传输进度（百分比/速率/ETA） |

## 人审字段（尽量少）

- `src` — 服务器源文件
- `dest` — 桌面侧目标（`user@host:~/Desktop/file` 或本地 mock 路径）
- `mode` — `scp` \| `mock` \| `copy`
- 可选：`ssh_port` / `ssh_identity`（写入 `ssh_opts`）

## 反向隧道（服务器 → 笔记本桌面）

笔记本：

```bash
ssh -N -R 2222:127.0.0.1:22 YOUR_JUMP_HOST
```

服务器验收后再开 download session，例如：

```text
把 /path/to/model.pt 下载到 user@127.0.0.1:~/Desktop/model.pt ，scp ssh_port=2222 ssh_identity=~/.ssh/id_ed25519
```

## Triggers

- `download_ok` → 巡检间隔 ×1.5
- `download_failed` → ×0.5
