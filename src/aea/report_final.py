"""Final report generation — md/txt always; canvas optional."""

from __future__ import annotations

import json
import os
from pathlib import Path

from aea.events import count_events, events_path
from aea.session import SessionStore
from aea.skills import get_skill
from aea.timefmt import format_cst


def generate_report(store: SessionStore) -> dict[str, str]:
    plan = store.load_plan()
    meta = store.load_meta()
    sch = store.load_schedule()
    created = format_cst(meta.created_at) if meta else "-"
    updated = format_cst(meta.updated_at) if meta else "-"
    lines = [
        f"# AEA Session Report — `{store.session_id}`",
        "",
        f"- generated_at: {format_cst()}",
        f"- status: {meta.status if meta else '?'}",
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
    if plan:
        for ref in plan.skills:
            lines.append(get_skill(ref.name).report_section(store, ref))
            lines.append("")

    if store.brief_path.exists():
        lines += ["## Brief", store.brief_path.read_text(encoding="utf-8"), ""]

    n_events = count_events(store.dir)
    if n_events == 0 and store.transcript_path.exists():
        n_events = sum(1 for _ in store.transcript_path.open(encoding="utf-8"))
    n_changes = len(list((store.dir / "changes").glob("*.json"))) if (store.dir / "changes").exists() else 0
    lines += [
        "## Audit",
        f"- events: {n_events} (`{events_path(store.dir)}`)",
        f"- change_files: {n_changes}",
        f"- decisions_jsonl: `{store.dir / 'decisions.jsonl'}`",
        "",
    ]

    md = "\n".join(lines)
    store.report_path.write_text(md, encoding="utf-8")
    store.report_txt_path.write_text(md, encoding="utf-8")

    from aea.token_usage import ensure_token_usage_summary

    ensure_token_usage_summary(store)

    out = {"report_md": str(store.report_path), "report_txt": str(store.report_txt_path)}
    canvas = _maybe_write_canvas(store, plan.goal if plan else store.session_id, meta.status if meta else "", n_events, n_changes)
    if canvas:
        out["canvas"] = canvas
    return out


def _maybe_write_canvas(store: SessionStore, goal: str, status: str, n_events: int, n_changes: int) -> str | None:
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
    path = dest_dir / f"aea-session-{safe}.canvas.tsx"
    goal_lit = json.dumps(goal[:120], ensure_ascii=False)
    body = f'''import {{ H1, Stack, Stat, Grid, Text, Table }} from "cursor/canvas";

export default function AeaSessionReport() {{
  return (
    <Stack gap={{16}} style={{{{ padding: 24 }}}}>
      <H1>AEA Session Report</H1>
      <Text tone="secondary">session {store.session_id}</Text>
      <Grid columns={{3}} gap={{12}}>
        <Stat label="status" value={json.dumps(status)} />
        <Stat label="events" value="{n_events}" />
        <Stat label="changes" value="{n_changes}" />
      </Grid>
      <Text>Goal: {{{goal_lit}}}</Text>
      <Text tone="secondary">generated {format_cst()}</Text>
      <Table
        headers={{["artifact", "path"]}}
        rows={{[
          ["report.md", {json.dumps(str(store.report_path))}],
          ["events.jsonl", {json.dumps(str(events_path(store.dir)))}],
          ["plan", {json.dumps(str(store.plan_md_path))}],
        ]}}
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
