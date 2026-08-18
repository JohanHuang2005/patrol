# Changelog

## 4.1.0 — 2026-08-18

Headline: **budget-stop notify**.

- Hitting `max_wakeups` / `max_wall_hours` sends Teams/webhook/file immediately (`kind=max_wakeups` / `max_wall_hours`). It no longer waits for `workloads_drained` (in-flight runs no longer swallow the mentor card).
- Explicit `supervise stop` / `run stop` still waits for drain, then sends `workloads_drained`.

Git tag: `v4.1` · Package: `4.1.0`

## 4.0.0 — 2026-08-18 (v4 first)

Start of the **v4** line. Headline: **Original brief on duty** + **queue stacks** (no supersede / no parent merge).

- Briefing injects **Original brief** (`store.load_brief()`) after Goal; ops digest lists queued run_id / overrides / parent
- Enqueue is **single-factor vs seed/defaults** — child overrides are the new whitelist keys only (no parent merge)
- Same-parent queued siblings **stay queued**; `supersede_queued_from_parent` removed
- `explore.max_new_variants_per_tick` is enforced per Engine tick
- New `patrol_queue_cancel` (CLI `queue-cancel` / MCP / Pi tool) cancels **queued** runs only — never kills running
- Pi prompt / patrol-ops: read the queue, cancel items that conflict with the Original brief, then enqueue

Git tag: `v4.0` · Package: `4.0.0` · **GitHub Release: v4 first (Latest)**

## 3.2.0 — 2026-08-12 (v3 final)

Final release of the **v3** line. Headline: **skill-scoped mentor notify** + durable MCP/Teams path.

- **Skill-scoped notify enrichment**: core `notify` stays generic (drain + Teams/webhook/file); optional `enrich_notify` on each skill supplies card facts / summary (`experiment`: goal · metric · best run; `download`: none)
- Discovery remains backward-compatible: external skills **without** `enrich_notify` still load
- Docs: [ADAPT.md](ADAPT.md) (project + skill adaptation, friendly checklist); CONTRIBUTING / ARCHITECTURE / CHANGELOG aligned
- CI: duck-type skill loading so Protocol optional hooks do not break plugins

Git tag: `v3.2` · Package: `3.2.0` · **GitHub Release: v3 final**

## 3.1.0 — 2026-08-12

Formerly published as `3.0.1` / tag `v3.0.1` — retagged to **`v3.1`** for a clean 3.x ladder.

Notify channels hardened for headless servers + Microsoft Teams private chat.

- **Microsoft Teams**: `PATROL_NOTIFY_TEAMS_WEBHOOK_URL` posts Adaptive Card by default (`PATROL_NOTIFY_TEAMS_FORMAT=adaptive`); also `text` / `messagecard`
- Docs: private-chat Workflow setup + `ChatThread` troubleshooting ([mcp.md](mcp.md))
- File inbox: `PATROL_NOTIFY_FILE` (default `~/.patrol/notify_inbox.jsonl`)
- Desktop `notify-send` default **off** (servers rarely have a notification bus)

Git tag: `v3.1` · Package: `3.1.0` (historical; was `3.0.1`)

## 3.0.0 — 2026-08-12

Start of the **v3** line: **MCP encapsulation** + mentor notify when workloads drain.

- Optional MCP server (`pip install -e ".[mcp]"` → `patrol-mcp` / `python -m patrol.mcp_server`); see [mcp.md](mcp.md)
- Full CLI tool surface for Cursor / Codex (supervise / plan / run / enqueue / notify / …)
- `patrol notify status|watch|test|send`: drain when stop + no `running`/`quiet` runs
- `supervise stop` / `run stop` still only stop the daemon (in-flight jobs continue) and start a background drain watcher
- Notify channels (initial): generic webhook + optional desktop + session `notify.jsonl`

Git tag: `v3.0` · Package: `3.0.0`

## 2.2.0 — 2026-08-10 (v2 final)

Final release of the **v2** line. Headline: **external / customer skills** without forking patrol.

- Discover skills via `PATROL_SKILL_PATHS`, `~/.patrol/skills/`, or `--skill-path` (same-name external overrides built-in)
- Same `skill.py` shape as built-ins; template at [`examples/external_skill_stub/`](../examples/external_skill_stub/); see [CONTRIBUTING.md](CONTRIBUTING.md)
- English-primary README with full [README.zh-CN.md](../README.zh-CN.md) switch
- Root community pointers: `CONTRIBUTING` / `SECURITY` / `CODE_OF_CONDUCT` / `CHANGELOG`
- Tip sanitization: neutralize lab / internal naming in docs, configs, and surface errors
- `download` skill: `watch` mode for Cursor-drag progress via `/proc` fd offset

Git tag: `v2.2` · Package: `2.2.0` · **GitHub Release: v2 final**

## 2.1.0 — 2026-08-10

- Replace built-in `upload` skill with lean `download` (`scp` | `mock` | `copy`); see [DOWNLOAD.md](DOWNLOAD.md)

Git tag: `v2.1` · Package: `2.1.0`

## 2.0.0 — 2026-08-10

Start of the v2 line after v1.6 final.

- Pluggable external / customer skills (`PATROL_SKILL_PATHS`, `--skill-path`, `--skill`)
- Secondary metrics naming; leaner normal-mode reports
- User-facing docs routing from the root README

Git tag: `v2.0` · Package: `2.0.0`

## 1.6.0 — 2026-08-07 (v1 final)

Open-source **patrol** release (final of the v1 line).

- Product rename to **patrol** (package, CLI, skills, Pi tools, GitHub repo)
- Project contract: `patrol.project.yaml` + `PATROL_*` only
- Built-in `upload` skill (replaced by `download` in 2.1.0)
- Chat-first UX via `.cursor/skills/patrol-caller`
- Configurable write deny-list: `PATROL_FORBIDDEN_WRITE_PREFIXES`
- CI (pytest 3.10/3.12); queue-depth unit test works without `nvidia-smi`
- Community docs under `docs/`

Git tag: `v1.6` · **GitHub Release: v1 final**

### Earlier v1 milestones

| Tag | Theme |
|-----|--------|
| v1.0 | NL session + pluggable skills |
| v1.1 | Skills-only (drop campaign CLI) |
| v1.2 | Guardrails and budgets |
| v1.3 | GPU ownership / explore guards |
| v1.4 | Records SSOT + caller skill |
| v1.5 | Human contract + GPU packing |
| **v1.6** | **v1 final** |

### v2 line

| Tag | Theme |
|-----|--------|
| v2.0 | External skills + docs routing |
| v2.1 | Lean `download` skill |
| **v2.2** | **v2 final** (external skills + OSS polish + watch) |

### v3 line

| Tag | Theme |
|-----|--------|
| v3.0 | MCP + drain notify |
| v3.1 | Teams Adaptive Card + file inbox (was `v3.0.1`) |
| **v3.2** | **v3 final** (skill-scoped notify + ADAPT docs) |

### v4 line

| Tag | Theme |
|-----|--------|
| v4.0 | **v4 first** (Original brief + stackable queue + `patrol_queue_cancel`) |
| **v4.1** | Budget-stop notify (`max_wakeups` / `max_wall_hours` fire immediately) |

**GitHub Releases policy:** only line finals / line firsts — `v1.6`, `v2.2`, `v3.2`, `v4.0` (Latest). Intermediate tags may exist without a Release.
