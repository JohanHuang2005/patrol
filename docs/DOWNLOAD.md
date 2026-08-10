# Download skill（服务器 → 桌面）

> 用户总入口：[../README.md](../README.md) · 装机：[DEPLOY.md](DEPLOY.md) · skill 说明：[../src/patrol/skills/download/SKILL.md](../src/patrol/skills/download/SKILL.md)

把**服务器工作区**上的文件拉到**本地桌面可达端点**。默认整文件 `scp`，不做分块续传。

小文件也可直接用 **Cursor 资源管理器拖拽 / Download**，不必开监督 session。`download` skill 适合需要周期监督、失败缩短间隔、出 `report.md` 的场景。

## Modes

| mode | 含义 |
|------|------|
| `scp` | 从服务器 `src` 推到 `user@host:path`（整文件一次） |
| `mock` / `copy` | 仅在服务器内拷贝，冒烟用（**不等于**已到笔记本桌面） |
| `watch` | 不传输；用读进程 fd 偏移报告传输进度（配合 Cursor 拖拽） |

## 反向隧道示例

笔记本侧先开反向隧道，让服务器能 `scp` 回桌面：

```bash
# 笔记本：把本地 22 暴露到跳板/服务器的 2222
ssh -N -R 2222:127.0.0.1:22 YOUR_JUMP_OR_SERVER
```

服务器上验收后再开 session，例如：

```bash
./scripts/patrol.sh supervise start --skills download --no-pi \
  --text "把 /path/to/model.pt 下载到 user@127.0.0.1:~/Desktop/model.pt ，scp ssh_port=2222 ssh_identity=~/.ssh/id_ed25519"
```

人审字段：`src`、`dest`、`mode`，可选 `ssh_port` / identity。

## 本地 mock 冒烟

```bash
./scripts/patrol.sh supervise start --skills download --no-pi \
  --text "每 10 秒把 examples/toy_project/patrol.project.yaml 下载到 records/_download_mock_dest/ ，本地 mock"
# approve → tick → report
```

## Triggers

- `download_ok` → 巡检间隔 ×1.5  
- `download_failed` → ×0.5  

## 测试

```bash
pytest -q tests/test_download.py tests/test_plan_smoke.py::test_plan_download_flow
```

> 旧的 `upload` 路径已移除；请改用 `download`。
