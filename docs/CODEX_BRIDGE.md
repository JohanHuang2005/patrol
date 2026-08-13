# Optional Codex Bridge

The normal Patrol workflow does not require Codex notification. When interactive hand-back is
wanted, start the terminal UI with `patrol-codex` instead of `codex`:

```bash
patrol-codex -C /path/to/workspace
```

Without `-p`, the interactive Codex and its App Server keep the user's normal default profile.
The model/provider selected independently by a Patrol Skill is unaffected.

The remaining arguments are normal Codex TUI arguments. `-p` / `--profile`, `-m` / `--model`,
`-c`, sandbox, approval, directory, skill, image, and initial-prompt options are passed to the TUI.
The selected profile plus explicit model/config/feature overrides are also applied to the App
Server, because a remote TUI cannot configure its already-running server by itself. No Codex config
file is rewritten.

## What the command owns

One invocation owns exactly three child components:

```text
patrol-codex
  -> Codex App Server on a random 127.0.0.1 port
  -> the normal Codex TUI connected with --remote
  -> one Patrol Bridge connected to that same server
```

The launcher prints a short connection ID. The full endpoint and random ID live in a mode-0600
temporary connection file. `PATROL_CODEX_CONNECTION` is inherited by Codex and commands it starts;
`CODEX_THREAD_ID` identifies the current conversation. A Patrol Session created by a command from
this Codex is registered immediately and durably freezes:

```text
connection ID + loopback endpoint + exact thread UUID
```

The Bridge only scans Patrol's small `records/` directory and only delivers Sessions whose three
values match its own connection. Two or three `patrol-codex` windows therefore have independent
ports and identities and cannot select one another. The Bridge never guesses the latest thread or
rewrites an existing binding.

Exiting the TUI terminates its Bridge and App Server and removes the temporary connection file.
Pending notification events remain durable in their Patrol Session; a closed TUI cannot receive
them, and they are not redirected elsewhere.

On Task completion, the Bridge posts one informational turn into the owning conversation. A Skill
may also call `ask_codex(...)` for a genuinely hard decision; routine observation and tuning stay
inside Patrol.

## Request/reply flow

```text
Patrol Skill calls ask_codex(...)
  -> records/<session>/notifications/events/<event_id>.json
  -> matching patrol-codex Bridge
  -> thread/resume + turn/start on the shared App Server
  -> response with continue | wait_user
  -> Skill consumes the response once
```

Codex returns exactly one bounded decision:

```json
{"action": "continue", "message": "one bounded instruction for Patrol"}
```

or:

```json
{"action": "wait_user", "message": "the exact question for the user"}
```

The response may guide Patrol only inside the Task's already approved authority. It cannot expand
permissions, mutate datasets, or change budgets. Slurm and Patrol lifecycle state remain with their
existing owners; the Bridge is only a durable request/reply channel.

One Session may have only one unresolved request. Repeating the same `dedupe_key` is idempotent;
another request is rejected until the prior reply is consumed. A Skill may request Codex three
times by default, then it must stop automatic work or wait for the user.

## Skill interface

```python
from patrol.codex_bridge import NotificationOutbox, ask_codex

decision = NotificationOutbox(store).take_decision()
if decision is None:
    event = ask_codex(
        store,
        summary="what is blocked and what was already tried",
        report_path=store.dir / "report.md",
        dedupe_key="stable-problem-key",
    )
elif decision.action == "continue":
    # Apply decision.message once inside the existing authority.
    ...
else:
    # Report decision.message to the user and stop automatic progress.
    ...
```

An injected turn is visible in the already-open TUI. If the thread is active, delivery stays
`busy` and the event remains pending. Requests and responses use atomic files; a durable response
prevents a duplicate Codex turn even if a later receipt is lost.

## Compatibility path

The older explicit manager remains available for an unloaded or dedicated thread:

```bash
patrol-codex-bridge --root /path/to/patrol --thread <exact-thread-uuid>
```

It uses `codex exec resume` and cannot inject into an active TUI writer. Prefer `patrol-codex` for
interactive use. This compatibility path does not auto-select a thread and is kept separate from
the shared App Server transport.

## Boundaries

- The App Server listener is random and loopback-only; the Bridge rejects non-loopback connection
  files. Do not expose it to the LAN.
- Run under the same user, `CODEX_HOME`, authentication, and hard-isolation boundary as Patrol.
- The report path must be readable from this host. Do not put credentials or dataset contents in
  event summaries.
- `PATROL_CODEX_CONNECTION` is launcher-owned. Do not copy it between shells or TUI windows.
- App Server WebSocket transport is experimental in Codex, so keep this integration optional and
  covered by the direct protocol tests.

See the official [Codex App Server](https://learn.chatgpt.com/docs/app-server) documentation. MCP is
not used as a reverse wakeup channel. Microsoft Teams remains a separate optional human-notification
sink; see [TEAMS_WORKFLOWS_RESEARCH.md](TEAMS_WORKFLOWS_RESEARCH.md).
