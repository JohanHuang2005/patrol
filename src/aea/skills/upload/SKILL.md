---
name: upload
description: >
  Periodically upload a local file to a destination (mock/copy/scp), verify, and
  adjust patrol interval from success/failure.
---

# Upload skill

Executable plugin: `src/aea/skills/upload/skill.py`

## Plan fields to review

- `src`, `dest`, `mode` (`mock`|`copy`|`scp`)
- schedule interval
