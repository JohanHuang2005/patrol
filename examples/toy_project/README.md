# toy_project

最小可监督 demo：指标 `score`，白名单 `lr` / `width` / `steps`。

> 总入口：[../../README.md](../../README.md) · 契约说明：[../../docs/CONTRACT.md](../../docs/CONTRACT.md)

```bash
# 在仓库根执行
./scripts/patrol.sh supervise start --skill experiment --project-root examples/toy_project \
  --text "监督 examples/toy_project，提高 score，干跑"
# Agent / CLI 会给出短计划；你确认后再：
./scripts/patrol.sh supervise start --text "…" --approve --daemon
./scripts/patrol.sh supervise report --session <id>
```

日常只看 **`report.md`**。排障加 `--records-mode debug`。
