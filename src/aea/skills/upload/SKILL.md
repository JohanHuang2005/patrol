---
name: upload
description: >
  Periodically upload a local file to a destination (mock/copy/scp), verify, and
  adjust patrol interval from success/failure.
---

# Upload skill

Executable plugin: `src/aea/skills/upload/skill.py`

外层入口：`.cursor/skills/aea-caller`（start / report / stop）。可执行配置写入 `session.json` 的 `draft_spec`/`spec.upload`。

## Plan fields to review

- `src`, `dest`, `mode` (`mock`|`copy`|`scp`)
- schedule interval（`session.json` → `schedule`）
