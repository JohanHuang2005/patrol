---
name: patrol-caller
description: >
  Outer Caller Skill for patrol. Use when a human asks in natural language to
  start, report on, or stop a supervised experiment / download session via
  Cursor, Codex, or Claude. Maps human intent to three commands only:
  start, report, stop. Supports customer skills via --skill / --skill-path.
  When the human explicitly requests terminal hand-back to Codex, route to the
  optional exact-thread Bridge after the Session is started.
  Do not expose the full patrol CLI tree to the human.
---

# patrol Caller (outer three intents)

> Human-facing overview: [README.md](../../../README.md) (English) / [README.zh-CN.md](../../../README.zh-CN.md).  
> Install: [docs/DEPLOY.md](../../../docs/DEPLOY.md). Customer skills: [docs/CONTRIBUTING.md](../../../docs/CONTRIBUTING.md).

## Call chain

```
Human (natural language)
  → Cursor / Codex / Claude (this skill)
    → this repo’s patrol (scripts/patrol.sh)
```

Talk only to the human; follow this skill. Inner patrol / enqueue is daemon + `patrol-ops` — **do not** expose the full CLI surface.

## Repo and entry

- patrol root: the clone that contains this skill (`scripts/patrol.sh`, `src/patrol/`, `records/`).
- Preferred invoke: `./scripts/patrol.sh …` with cwd = repo root.
- Thin aliases:

| Intent | Spoken | CLI |
|--------|--------|-----|
| `start` | start a task | `patrol supervise start --text "…"` |
| `report` | report / progress | `patrol supervise report [--session ID]` |
| `stop` | stop | `patrol supervise stop [--session ID]` |

Customer skills:

```bash
./scripts/patrol.sh --skill-path /path/to/skill_root skills
./scripts/patrol.sh supervise start --skill <name> --skill-path /path/to/skill_root --text "…"
```

Or set `PATROL_SKILL_PATHS`, or place packages under `~/.patrol/skills/<name>/`.

## When to use which intent

1. **start** — open a supervision / explore / periodic download session; optional customer skill.
2. **report** — progress and results (`report.md` is the source of truth).
3. **stop** — stop the current supervision / daemon.

Do not outer-poll `run tick --pi`; long runs must use the daemon.

## start flow (always pause for human review)

1. **Read-only probe (before approve)**: read the project’s `patrol.project.yaml`, how launch / overrides attach, metric fields; scan train entry if needed. **Do not** edit files, run training, or write `runs/`.
2. Parse intent: **skill name**, **project**, **metric list** (first = primary, rest secondary).
3. Normalize / expand the brief (include probe findings and a concrete whitelist subset; do not dump the full whitelist by default).
4. Call:
   ```bash
   ./scripts/patrol.sh supervise start --text "<expanded brief>" \
     [--skill NAME] [--skill-path DIR] [--project-root PATH] [--records-mode normal|debug]
   ```
5. Parse JSON: note `session_id`, set `PATROL_ACTIVE_SESSION=<session_id>`.
6. **Keep the human-facing plan short**: prefer `plan_summary` / `review_required` (skill source, project, primary/secondary metrics, whitelist, seed, gpus) plus one or two probe sentences. For an Agent-enabled Skill, also show provider/model/thinking, schedule, budgets, and its Skill-supplied authorization summary. **Do not** paste full `plan_md` or raw JSON (debug returns full `plan_md`).
7. Before human confirmation: **do not** add `--approve`. After confirm:
   ```bash
   ./scripts/patrol.sh supervise start --text "<same or revised brief>" --skill NAME --approve --daemon
   ```
   Or: `plan approve` + `run start`.
8. Tell the human: task is running in the background; use report for progress; stop to end. Ordinary users only need the report — not `session.json` / `journal.jsonl` (use `--records-mode debug` for debugging).
   Stop may wait for an already-started Skill mutation; after it returns, a new mutation cannot start
   until explicit resume. Resume refuses while the old daemon is still terminating.

Scope: explore = whitelist enqueue, not classic HPO; failed runs are not auto-retried with the same config.

## report

```bash
./scripts/patrol.sh supervise report --session "$PATROL_ACTIVE_SESSION"
```

Summarize `report_preview` / `report.md` in plain language: status, metrics, key trials. Do not send people into `debug/` or JSON.

## stop

```bash
./scripts/patrol.sh supervise stop --session "$PATROL_ACTIVE_SESSION"
```

## Optional Codex hand-back

Reach [CODEX_BRIDGE.md](../../../docs/CODEX_BRIDGE.md) only when the human explicitly asks for Codex
hand-back. The supported interactive path starts with `patrol-codex` rather than `codex`; do not
launch another manager, copy a recent thread, or select a connection. The launcher already provides
the exact App Server connection in `PATROL_CODEX_CONNECTION`, and `CODEX_THREAD_ID` identifies this
conversation. Sessions created by commands in this Codex bind automatically. Pass neither value
explicitly to `ask_codex` unless testing.

If the current Codex was not launched by `patrol-codex`, explain that hand-back requires opening a
new injectable TUI; do not guess or attach to another window. Several `patrol-codex` invocations are
safe because each Session freezes that invocation's connection ID, endpoint, and thread ID.

## Session handle

- Remember `session_id` from `start` in the conversation; prefer `export PATROL_ACTIVE_SESSION=…`.
- `--session` on `report` / `stop` may be omitted when the env var is set.

## records (user mental model)

- **normal**: user surface is mainly `report.md`; engine still has `session.json` / `runtime.json`.
- **debug**: also `journal.jsonl`, `debug/` audit.

## Install as a user-level skill

```bash
ln -sfn "$(pwd)/.cursor/skills/patrol-caller" ~/.cursor/skills/patrol-caller
ln -sfn "$(pwd)/.cursor/skills/patrol-caller" ~/.codex/skills/patrol-caller
```

Canonical source: `.cursor/skills/patrol-caller/` in this repo.

## Do not

- Teach `enqueue` / `schedule` / `attach` / full `plan/*` `run/*` as the daily entry.
- Recursively `tick --pi` in a patrol context.
- Skip human review and `--approve` unless the user clearly says to approve and start.
- Approve an Agent-enabled Skill when its trusted source, Agent settings, schedule, or budgets have
  not been shown to the human.
- Treat records JSON as the user UI.
