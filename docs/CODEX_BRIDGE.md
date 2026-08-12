# Optional Codex notification bridge

The Codex Bridge is an optional sidecar. It watches one exact Patrol Session, persists one small
event when that Session completes or stops for a non-manual reason, and asks one exact Codex thread
to review the report. The normal `start / report / stop` workflow is unchanged when the sidecar is
not running.

## Flow

```text
records/<session_id>/session.json
  -> patrol-codex-bridge
  -> notifications/events/<event_id>.json
  -> codex exec --sandbox read-only resume <exact-thread-id>
  -> notifications/delivery/<event_id>.json
```

The event contains only a stable ID, Session ID, kind, bounded summary, and exact `report.md` path.
It contains no logs, credentials, dataset content, or command. The receipt records delivery status
and attempt count. Slurm and Patrol lifecycle state remain in their existing owners;
the outbox is only notification evidence.

## Run it

Install the repository in the Codex host environment, then start one sidecar after Patrol returns a
Session ID:

```bash
python3 -m pip install -e .
patrol-codex-bridge \
  --root /absolute/path/to/patrol \
  --session <patrol-session-id> \
  --thread <exact-codex-thread-uuid>
```

When Codex launches Patrol, the exact current ID is normally available as `CODEX_THREAD_ID`, so the
`--thread` argument may be omitted. `PATROL_CODEX_THREAD_ID` is the explicit override. Use `--once`
for a single diagnostic attempt; the default process waits with a 30-second interval, three bounded
delivery attempts, and a seven-day wall-time limit. Run it under the same process manager used for
other long-lived local services if host-restart recovery is required.

Only one Bridge may own a Session. It reads that Session's exact directory and never searches for a
"latest" Codex thread or scans experiment outputs.

## No hidden fork

The Bridge calls `thread/resume` with the recorded UUID and never calls `thread/fork`. Codex App
Server enforces a single active writer. If an IDE or another App Server owns the thread, delivery
returns `busy`; the event stays pending until the owner releases it or the Bridge wall-time bound is
reached.

This is the safe behavior, but it has an important UI limit: a separately launched Bridge cannot
inject into a thread that the currently open IDE panel still owns, even when that panel is idle. It
also cannot guarantee that an already-open panel refreshes live after an external turn. Close or
unload that thread before delivery, use a dedicated Bridge-managed thread, or later place the UI and
Bridge behind the same shared App Server. A full application restart is not inherently required,
but the original writer must release the thread.

## Delivery states

| State | Meaning |
|---|---|
| `waiting` | Session has no meaningful notification yet |
| `busy` | Exact Codex thread has another writer; event remains pending |
| `retryable` | Temporary App Server/turn failure; bounded retry remains |
| `delivered` | The notification turn completed and a receipt was written |
| `failed` | Permanent error or retry limit reached; human action is required |
| `ignored` | Session was stopped manually, so no automatic hand-back was sent |
| `timed_out` | Bridge wall-time ended; pending event was retained |

Delivery is at-least-once. A crash after Codex accepts a turn but before the receipt is written can
produce a duplicate retry; the stable event ID in every prompt makes the duplicate visible.

## Security and deployment boundary

- Run the Bridge on the persistent Codex host, under the same user, `CODEX_HOME`, and authentication
  boundary as the target thread. Do not run it on a Slurm compute node.
- Every notification turn uses Codex's non-interactive `read-only` sandbox. The event grants no new
  write authority.
- The target thread's existing provider and model are preserved; the Bridge does not select or
  override them.
- The report path must be readable from the Codex host. The Bridge does not copy remote logs or
  artifacts.
- Microsoft Teams is a separate optional human-notification sink and is not implemented by this
  sidecar. Teams failure must never become Patrol or Codex lifecycle state. Deployment findings are
  preserved in [TEAMS_WORKFLOWS_RESEARCH.md](TEAMS_WORKFLOWS_RESEARCH.md).

The CLI delegates thread resume and turn execution to Codex's own App Server implementation instead
of duplicating that protocol in Patrol. See the official
[Codex App Server](https://learn.chatgpt.com/docs/app-server) and
[Codex SDK](https://learn.chatgpt.com/docs/codex-sdk) guides. A normal MCP server is not a reverse
wakeup channel and is not used.
