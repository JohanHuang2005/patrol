"""Final report generation — report.md on demand (progress + results)."""

from __future__ import annotations

import json
import os
from pathlib import Path

from patrol.events import count_events, iter_journal, journal_path
from patrol.session import SessionStore
from patrol.skills import get_skill
from patrol.timefmt import format_cst


def generate_report(store: SessionStore) -> dict[str, str]:
    plan = store.load_plan()
    meta = store.load_meta()
    sch = store.load_schedule()
    created = format_cst(meta.created_at) if meta else "-"
    updated = format_cst(meta.updated_at) if meta else "-"
    lines = [
        f"# patrol Session Report — `{store.session_id}`",
        "",
        f"- generated_at: {format_cst()}",
        f"- status: {meta.status if meta else '?'}",
        f"- records_mode: {store.records_mode}",
        f"- created_at: {created}",
        f"- updated_at: {updated}",
        f"- wakeups: {meta.wakeups if meta else 0}",
        f"- failures: {meta.failures if meta else 0}",
        f"- stopped_reason: {meta.stopped_reason if meta else None}",
        "",
        "## Goal",
        (plan.goal if plan else ""),
        "",
        "## Success criteria",
        (plan.success_criteria if plan else ""),
        "",
        "## Schedule",
        f"- initial: {sch.initial_interval_sec}s",
        f"- current: {sch.current_interval_sec}s",
        f"- next_wake_at: {format_cst(sch.next_wake_at) if sch.next_wake_at else '-'}",
        f"- adjust_log: {json.dumps(sch.adjust_log[-10:], ensure_ascii=False)}",
        "",
    ]
    if plan and plan.intent:
        intent = plan.resolved_intent()
        if intent.proposal_notes:
            lines += [
                "## Intent / proposal notes",
                "```json",
                json.dumps(intent.proposal_notes, ensure_ascii=False, indent=2),
                "```",
                "",
            ]
    if plan:
        for ref in plan.skills:
            raw_objective = (ref.config or {}).get("objective")
            obj = raw_objective if isinstance(raw_objective, dict) else {}
            secs = obj.get("secondary_metrics") or []
            src = (ref.config or {}).get("skill_source")
            if src or secs:
                lines += ["## Skill binding", ""]
                lines.append(f"- skill: `{ref.name}`")
                if src:
                    lines.append(f"- source: `{src}`")
                if obj.get("primary_metric"):
                    lines.append(
                        f"- primary_metric: `{obj.get('primary_metric')}` "
                        f"(higher_is_better={obj.get('higher_is_better')})"
                    )
                if secs:
                    lines.append("- secondary_metrics:")
                    for s in secs:
                        if isinstance(s, dict):
                            lines.append(
                                f"  - `{s.get('name')}` "
                                f"(higher_is_better={s.get('higher_is_better')})"
                            )
                        else:
                            lines.append(f"  - `{s}`")
                lines.append("")
            lines.append(get_skill(ref.name).report_section(store, ref))
            lines.append("")

    brief = store.load_brief()
    if brief:
        lines += ["## Brief", brief, ""]

    revises: list = []
    n_events = 0
    if store.is_debug:
        trials = list(iter_journal(store.dir, kinds={"trial"}))
        progresses = list(iter_journal(store.dir, kinds={"run_progress"}))
        thinks = list(iter_journal(store.dir, kinds={"think"}))
        revises = list(iter_journal(store.dir, kinds={"spec_revise"}))

        lines += ["## Progress (run_progress deltas)", ""]
        if not progresses:
            lines.append("_No run_progress events yet._")
        else:
            for row in progresses[-20:]:
                deltas = row.get("deltas") or []
                lines.append(
                    f"- `{row.get('ts_cst')}` launched={row.get('launched_runs')} "
                    f"queue={row.get('queue_len')} deltas={len(deltas)}"
                )
                for d in deltas[:8]:
                    lines.append(f"  - `{json.dumps(d, ensure_ascii=False)}`")
        lines.append("")

        lines += ["## Config changes (spec_revise)", ""]
        if not revises:
            lines.append("_None._")
        else:
            for row in revises[-20:]:
                summary = row.get("summary") or row.get("change_kind")
                lines.append(f"- `{row.get('ts_cst')}` {summary}")
        lines.append("")

        lines += ["## Trials (enqueue decisions)", ""]
        if not trials:
            lines.append("_None._")
        else:
            for row in trials[-30:]:
                lines.append(
                    f"- `{row.get('ts_cst')}` action={row.get('action')} "
                    f"reason={row.get('reason')} child={row.get('child_run_id')}"
                )
        lines.append("")

        lines += ["## Compressed think", ""]
        if not thinks:
            lines.append("_None._")
        else:
            for row in thinks[-10:]:
                summary = str(row.get("summary") or "")[:400]
                lines.append(f"- `{row.get('ts_cst')}` {summary}")
        lines.append("")

        n_events = count_events(store.dir)
        lines += [
            "## Audit (debug)",
            f"- journal_events: {n_events} (`{journal_path(store.dir)}`)",
            f"- runtime: `{store.runtime_path}`",
            f"- session: `{store.session_path}`",
            "",
        ]
    else:
        lines += [
            "## Notes",
            "- Primary user artifact: this `report.md`.",
            "- Daemon state stays in `session.json` / `runtime.json` (internal).",
            "- For journal / audit trails, create the session with `--records-mode debug`.",
            "",
        ]

    md = "\n".join(lines)
    store.report_path.write_text(md, encoding="utf-8")

    from patrol.token_usage import ensure_token_usage_summary

    ensure_token_usage_summary(store)

    out = {"report_md": str(store.report_path)}
    canvas = _maybe_write_canvas(
        store,
        plan.goal if plan else store.session_id,
        meta.status if meta else "",
        n_events,
        len(revises),
    )
    if canvas:
        out["canvas"] = canvas
    return out


def _maybe_write_canvas(
    store: SessionStore,
    goal: str,
    status: str,
    n_events: int,
    n_changes: int,
) -> str | None:
    canvas_dir = os.environ.get("CURSOR_CANVAS_DIR")
    if not canvas_dir:
        home = Path.home()
        candidates = sorted((home / ".cursor" / "projects").glob("*/canvases"))
        if candidates:
            canvas_dir = str(candidates[0])
    if not canvas_dir:
        return None
    dest_dir = Path(canvas_dir)
    if not dest_dir.is_dir():
        return None
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in store.session_id)[:60]
    path = dest_dir / f"patrol-session-{safe}.canvas.tsx"
    goal_lit = json.dumps(goal[:120], ensure_ascii=False)
    rows = [["report.md", json.dumps(str(store.report_path))]]
    if store.is_debug:
        rows.append(["journal.jsonl", json.dumps(str(journal_path(store.dir)))])
        rows.append(["session.json", json.dumps(str(store.session_path))])
    rows_lit = json.dumps(rows)
    body = f'''import {{ H1, Stack, Stat, Grid, Text, Table }} from "cursor/canvas";

export default function PatrolSessionReport() {{
  return (
    <Stack gap={{16}} style={{{{ padding: 24 }}}}>
      <H1>patrol Session Report</H1>
      <Text tone="secondary">session {store.session_id}</Text>
      <Grid columns={{3}} gap={{12}}>
        <Stat label="status" value={json.dumps(status)} />
        <Stat label="journal" value="{n_events}" />
        <Stat label="spec_revise" value="{n_changes}" />
      </Grid>
      <Text>Goal: {{{goal_lit}}}</Text>
      <Text tone="secondary">generated {format_cst()}</Text>
      <Table
        headers={{["artifact", "path"]}}
        rows={{{rows_lit}}}
      />
    </Stack>
  );
}}
'''
    try:
        path.write_text(body, encoding="utf-8")
        return str(path)
    except Exception:
        return None
