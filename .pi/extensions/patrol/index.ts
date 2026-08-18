/**
 * patrol as Pi tools — NL session path only (plan → approve → run).
 */
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "@sinclair/typebox";
import { spawn } from "node:child_process";
import * as fs from "node:fs";
import * as path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "../../..");
const PATROL_SH = path.join(REPO_ROOT, "scripts", "patrol.sh");

function runCmd(
  argv: string[],
  opts: { cwd?: string; timeoutMs?: number } = {},
): Promise<{ code: number; stdout: string; stderr: string }> {
  return new Promise((resolve) => {
    const child = spawn(argv[0], argv.slice(1), {
      cwd: opts.cwd || REPO_ROOT,
      env: {
        ...process.env,
        PYTHONPATH: path.join(REPO_ROOT, "src") + (process.env.PYTHONPATH ? `:${process.env.PYTHONPATH}` : ""),
      },
    });
    let stdout = "";
    let stderr = "";
    const timer =
      opts.timeoutMs != null
        ? setTimeout(() => {
            child.kill("SIGTERM");
          }, opts.timeoutMs)
        : null;
    child.stdout.on("data", (d) => {
      stdout += String(d);
    });
    child.stderr.on("data", (d) => {
      stderr += String(d);
    });
    child.on("close", (code) => {
      if (timer) clearTimeout(timer);
      resolve({ code: code ?? 1, stdout, stderr });
    });
  });
}

function patrolCli(args: string[], timeoutMs = 120_000) {
  if (!fs.existsSync(PATROL_SH)) {
    return Promise.resolve({
      code: 1,
      stdout: "",
      stderr: `missing ${PATROL_SH}`,
    });
  }
  return runCmd(["bash", PATROL_SH, ...args], { timeoutMs });
}

function okText(title: string, body: string) {
  return {
    content: [{ type: "text" as const, text: `${title}\n\n${body}`.trim() }],
    details: {},
  };
}

function tryParseJson(text: string): unknown | null {
  const trimmed = text.trim();
  if (!trimmed.startsWith("{") && !trimmed.startsWith("[")) {
    return null;
  }
  try {
    return JSON.parse(trimmed);
  } catch {
    return null;
  }
}

function formatToolBody(res: { code: number; stdout: string; stderr: string }, maxChars = 6000) {
  const raw = (res.stdout + (res.stderr ? `\n${res.stderr}` : "")).trim();
  if (raw.length <= maxChars) {
    return raw;
  }
  return raw.slice(0, maxChars) + `\n… [truncated ${raw.length - maxChars} chars]`;
}

function patrolBoundaryRoot(): string | null {
  const root = process.env.PATROL_PROJECT_ROOT;
  return root && root.trim() ? path.resolve(root.trim()) : null;
}

function isPatrolMode(): boolean {
  return process.env.PATROL_MODE === "1";
}

function pathWithinBoundary(absPath: string, boundary: string): boolean {
  const rel = path.relative(boundary, absPath);
  return rel === "" || (!rel.startsWith("..") && !path.isAbsolute(rel));
}

/** Optional deny-list from PATROL_FORBIDDEN_WRITE_PREFIXES (comma-separated). */
function forbiddenWritePrefixes(): string[] {
  const raw = process.env.PATROL_FORBIDDEN_WRITE_PREFIXES || "";
  return raw
    .split(",")
    .map((p) => p.trim())
    .filter(Boolean)
    .map((p) => path.resolve(p.replace(/\/+$/, "") || p));
}

function isForbiddenWritePath(absPath: string): boolean {
  const norm = path.resolve(absPath);
  for (const prefix of forbiddenWritePrefixes()) {
    if (norm === prefix || norm.startsWith(prefix + path.sep)) {
      return true;
    }
  }
  return false;
}

function resolveToolPath(cwd: string, raw: string): string {
  return path.resolve(cwd, raw);
}

const PATROL_TOOLS = [
  "patrol_enqueue",
  "patrol_queue_cancel",
  "patrol_update_hardware",
  "patrol_report",
  "patrol_plan_get",
];

export default function patrolExtension(pi: ExtensionAPI) {
  const PATROL_EXT_PROMPT =
    "\n\n# patrol\n" +
    "Only the NL session path: `patrol_plan_start` → show plan to the human → " +
    "`patrol_plan_revise` / `patrol_plan_approve` → daemon / `patrol_run_tick`.\n" +
    "Skills (experiment/upload) draft configs (whitelist, objective, …) into the plan for human review.\n" +
    "After approve, human-reviewed fields (whitelist, objective, gpus, seed, project_root) are immutable.\n" +
    "One **supervision task** = one session under `records/<session_id>/`.\n" +
    "Legacy `campaigns/*.yaml` / `patrol tick --campaign` are removed.\n" +
    "\n## Patrol / explore rules (critical)\n" +
    "- When a run shows `next=await_pi`, call `patrol_enqueue` with whitelist `override`s from that parent.\n" +
    "- Config exploration MUST use `patrol_enqueue` only (approved whitelist overrides); never shell-edit configs.\n" +
    "- Do **not** call `patrol_plan_revise` on patrol — expanding whitelist requires a new session / human re-approve.\n" +
    "- GPU packing: default `max_jobs_per_gpu=1`. After observing `used_gpu_memory_mb` in ops digest, " +
    "call `patrol_update_hardware` to set `launch_reserve_mb≈need*1.2–1.5` and raise `max_jobs_per_gpu`.\n" +
    "- Enqueue when queue has capacity (`queue_len < queue_capacity` in ops digest).\n" +
    "- One whitelist key per trial relative to seed/defaults; do not inherit parent overrides.\n" +
    "- Queued siblings stay queued. Cancel invalid queued runs with `patrol_queue_cancel` (never running).\n" +
    "- If `enqueue_backpressure=true`, wait for launch/completion or cancel invalid queued items first.\n" +
    "- Prefer `patrol_enqueue` over shell hacks. Do not call `patrol_run_tick` with `pi=true` from inside patrol (avoids recursion).\n";

  const PATROL_PROMPT =
    "\n\n## Patrol mode (PATROL_MODE=1)\n" +
    "- Only use: patrol_enqueue, patrol_queue_cancel, patrol_update_hardware, patrol_report, patrol_plan_get.\n" +
    "- Do not use bash/write/edit or patrol_plan_revise; whitelist via patrol_enqueue; packing knobs via patrol_update_hardware.\n" +
    "- File read/write/edit/bash are sandboxed to PATROL_PROJECT_ROOT when set.\n" +
    "- Never write under paths listed in PATROL_FORBIDDEN_WRITE_PREFIXES.\n";
  pi.on("before_agent_start", async (event) => ({
    systemPrompt: event.systemPrompt + PATROL_EXT_PROMPT + (isPatrolMode() ? PATROL_PROMPT : ""),
  }));

  pi.on("session_start", async () => {
    if (isPatrolMode() && typeof pi.setActiveTools === "function") {
      pi.setActiveTools(PATROL_TOOLS);
    }
  });

  // Patrol path sandbox: block read/write/edit/bash outside project root when boundary is set.
  // Also hard-deny writes under mentor home even if somehow in-boundary.
  if (isPatrolMode()) {
    const boundary = patrolBoundaryRoot();
    if (boundary) {
      pi.registerTool({
        name: "read",
        label: "read (patrol sandbox)",
        description: "Read files under the experiment project root only (patrol mode).",
        parameters: Type.Object({
          path: Type.String(),
        }),
        async execute(_id, params, _signal, _onUpdate, ctx) {
          const abs = resolveToolPath(ctx.cwd, params.path);
          if (!pathWithinBoundary(abs, boundary)) {
            return okText(
              "read blocked",
              `Access denied: "${params.path}" is outside PATROL_PROJECT_ROOT (${boundary}).`,
            );
          }
          try {
            const text = fs.readFileSync(abs, "utf-8");
            return okText("read", text.slice(0, 8000));
          } catch (err) {
            return okText("read error", String(err));
          }
        },
      });

      pi.registerTool({
        name: "write",
        label: "write (patrol sandbox)",
        description:
          "Blocked for config changes in patrol; only paths under PATROL_PROJECT_ROOT are considered, and mentor home is always denied.",
        parameters: Type.Object({
          path: Type.String(),
          content: Type.Optional(Type.String()),
        }),
        async execute(_id, params, _signal, _onUpdate, ctx) {
          const abs = resolveToolPath(ctx.cwd, params.path);
          if (isForbiddenWritePath(abs)) {
            return okText(
              "write blocked",
              `Access denied: writes under a PATROL_FORBIDDEN_WRITE_PREFIXES path are forbidden.`,
            );
          }
          if (!pathWithinBoundary(abs, boundary)) {
            return okText(
              "write blocked",
              `Access denied: "${params.path}" is outside PATROL_PROJECT_ROOT (${boundary}).`,
            );
          }
          return okText(
            "write blocked",
            "Patrol mode: use patrol_enqueue instead of write.",
          );
        },
      });

      pi.registerTool({
        name: "edit",
        label: "edit (patrol sandbox)",
        description:
          "Blocked for config/code edits in patrol; outside PATROL_PROJECT_ROOT and mentor home are denied.",
        parameters: Type.Object({
          path: Type.String(),
        }),
        async execute(_id, params, _signal, _onUpdate, ctx) {
          const abs = resolveToolPath(ctx.cwd, params.path);
          if (isForbiddenWritePath(abs)) {
            return okText(
              "edit blocked",
              `Access denied: edits under a PATROL_FORBIDDEN_WRITE_PREFIXES path are forbidden.`,
            );
          }
          if (!pathWithinBoundary(abs, boundary)) {
            return okText(
              "edit blocked",
              `Access denied: "${params.path}" is outside PATROL_PROJECT_ROOT (${boundary}).`,
            );
          }
          return okText(
            "edit blocked",
            "Patrol mode: use patrol_enqueue instead of edit.",
          );
        },
      });

      pi.registerTool({
        name: "bash",
        label: "bash (patrol sandbox)",
        description:
          "Shell is disabled in patrol mode (prevents escaping PATROL_PROJECT_ROOT / mentor home).",
        parameters: Type.Object({
          command: Type.Optional(Type.String()),
        }),
        async execute() {
          return okText(
            "bash blocked",
            "Patrol mode: bash is disabled. Use patrol_enqueue / patrol_queue_cancel / patrol_update_hardware / patrol_report / patrol_plan_get only.",
          );
        },
      });
    }
  }

  pi.registerTool({
    name: "patrol_skills",
    label: "patrol Skills",
    description: "List installed patrol skills.",
    parameters: Type.Object({}),
    async execute() {
      const res = await patrolCli(["skills"], 30_000);
      return okText("patrol_skills", (res.stdout + "\n" + res.stderr).trim());
    },
  });

  pi.registerTool({
    name: "patrol_plan_start",
    label: "patrol Plan Start",
    description: "Draft a session plan from natural language (skill proposes configs).",
    parameters: Type.Object({
      text: Type.String(),
      skill: Type.Optional(Type.String()),
      project_root: Type.Optional(Type.String()),
    }),
    async execute(_id, params) {
      const args = ["plan", "start", "--text", params.text];
      if (params.skill) args.push("--skill", params.skill);
      if (params.project_root) args.push("--project-root", params.project_root);
      const res = await patrolCli(args, 60_000);
      return okText("patrol_plan_start", (res.stdout + "\n" + res.stderr).trim());
    },
  });

  pi.registerTool({
    name: "patrol_plan_revise",
    label: "patrol Plan Revise",
    description:
      "Revise a draft plan with more natural language (pre-approve only). " +
      "After approve, human-reviewed fields are immutable; patrol must use patrol_enqueue.",
    parameters: Type.Object({
      session: Type.String(),
      text: Type.String(),
      skill: Type.Optional(Type.String()),
    }),
    async execute(_id, params) {
      if (isPatrolMode()) {
        return okText(
          "patrol_plan_revise blocked",
          "Patrol mode: patrol_plan_revise is disabled after approve. " +
            "Use patrol_enqueue within the approved whitelist, or start a new session to change the contract.",
        );
      }
      const args = ["plan", "revise", "--session", params.session, "--text", params.text];
      if (params.skill) args.push("--skill", params.skill);
      const res = await patrolCli(args, 60_000);
      return okText("patrol_plan_revise", (res.stdout + "\n" + res.stderr).trim());
    },
  });

  pi.registerTool({
    name: "patrol_plan_approve",
    label: "patrol Plan Approve",
    description: "Approve plan after human review.",
    parameters: Type.Object({ session: Type.String() }),
    async execute(_id, params) {
      const res = await patrolCli(["plan", "approve", "--session", params.session], 30_000);
      return okText("patrol_plan_approve", (res.stdout + "\n" + res.stderr).trim());
    },
  });

  pi.registerTool({
    name: "patrol_plan_get",
    label: "patrol Plan Get",
    description: "Show session plan summary (compact by default).",
    parameters: Type.Object({
      session: Type.String(),
      full: Type.Optional(Type.Boolean({ description: "Return complete plan JSON and plan_md" })),
    }),
    async execute(_id, params) {
      const args = ["plan", "get", "--session", params.session];
      if (params.full) args.push("--full");
      const res = await patrolCli(args, 30_000);
      return okText("patrol_plan_get", formatToolBody(res));
    },
  });

  pi.registerTool({
    name: "patrol_run_tick",
    label: "patrol Run Tick",
    description: "One wakeup for an approved session (compact summary by default).",
    parameters: Type.Object({
      session: Type.String(),
      pi: Type.Optional(Type.Boolean()),
      full: Type.Optional(Type.Boolean({ description: "Return complete tick payload" })),
    }),
    async execute(_id, params) {
      const args = ["run", "tick", "--session", params.session];
      if (params.pi) args.push("--pi");
      if (params.full) args.push("--full");
      const res = await patrolCli(args, 300_000);
      return okText("patrol_run_tick", formatToolBody(res));
    },
  });

  pi.registerTool({
    name: "patrol_enqueue",
    label: "patrol Enqueue",
    description:
      "Enqueue a whitelist explore run from a parent run_id when queue has capacity. " +
      "Overrides are relative to seed/defaults (not merged with parent). " +
      "Queued siblings stay queued. Use when next=await_pi.",
    parameters: Type.Object({
      session: Type.String(),
      from_run: Type.String({ description: "Parent run_id" }),
      overrides: Type.Array(Type.String(), {
        description: "Whitelist overrides like lr=0.0001 (one or more)",
        minItems: 1,
      }),
      hypothesis: Type.Optional(Type.String()),
    }),
    async execute(_id, params) {
      const args = [
        "enqueue",
        "--session",
        params.session,
        "--from-run",
        params.from_run,
      ];
      for (const ov of params.overrides || []) {
        args.push("--override", ov);
      }
      if (params.hypothesis) {
        args.push("--hypothesis", params.hypothesis);
      }
      const res = await patrolCli(args, 60_000);
      const parsed = tryParseJson(res.stdout);
      const body =
        parsed && typeof parsed === "object"
          ? JSON.stringify(parsed, null, 2)
          : formatToolBody(res);
      return okText("patrol_enqueue", body);
    },
  });

  pi.registerTool({
    name: "patrol_queue_cancel",
    label: "patrol Queue Cancel",
    description:
      "Cancel a queued run that conflicts with the Original brief or is already-regressed. " +
      "Does not kill running jobs.",
    parameters: Type.Object({
      session: Type.String(),
      run_id: Type.String({ description: "Queued run_id" }),
      reason: Type.Optional(Type.String()),
    }),
    async execute(_id, params) {
      const args = [
        "queue-cancel",
        "--session",
        params.session,
        "--run-id",
        params.run_id,
      ];
      if (params.reason) {
        args.push("--reason", params.reason);
      }
      const res = await patrolCli(args, 60_000);
      const parsed = tryParseJson(res.stdout);
      const body =
        parsed && typeof parsed === "object"
          ? JSON.stringify(parsed, null, 2)
          : formatToolBody(res);
      return okText("patrol_queue_cancel", body);
    },
  });

  pi.registerTool({
    name: "patrol_update_hardware",
    label: "patrol Update Hardware",
    description:
      "Update GPU packing knobs after approve (idle_min_free_mb, launch_reserve_mb, max_jobs_per_gpu, …). " +
      "Does NOT change whitelist/objective/gpus/seed/project_root. " +
      "Keep max_jobs_per_gpu=1 until used_gpu_memory_mb samples are available.",
    parameters: Type.Object({
      session: Type.String(),
      idle_min_free_mb: Type.Optional(Type.Number()),
      launch_reserve_mb: Type.Optional(Type.Number()),
      max_jobs_per_gpu: Type.Optional(
        Type.Union([Type.Number(), Type.Literal("null"), Type.Literal("none")]),
      ),
      idle_util_pct: Type.Optional(Type.Number()),
      idle_mem_mb: Type.Optional(Type.Number()),
      max_queue_depth: Type.Optional(Type.Number()),
    }),
    async execute(_id, params) {
      const args = ["update-hardware", "--session", params.session];
      if (params.idle_min_free_mb != null) {
        args.push("--idle-min-free-mb", String(params.idle_min_free_mb));
      }
      if (params.launch_reserve_mb != null) {
        args.push("--launch-reserve-mb", String(params.launch_reserve_mb));
      }
      if (params.max_jobs_per_gpu != null) {
        args.push("--max-jobs-per-gpu", String(params.max_jobs_per_gpu));
      }
      if (params.idle_util_pct != null) {
        args.push("--idle-util-pct", String(params.idle_util_pct));
      }
      if (params.idle_mem_mb != null) {
        args.push("--idle-mem-mb", String(params.idle_mem_mb));
      }
      if (params.max_queue_depth != null) {
        args.push("--max-queue-depth", String(params.max_queue_depth));
      }
      if (args.length === 3) {
        return okText(
          "patrol_update_hardware",
          JSON.stringify({ ok: false, error: "provide at least one hardware field" }, null, 2),
        );
      }
      const res = await patrolCli(args, 60_000);
      const parsed = tryParseJson(res.stdout);
      const body =
        parsed && typeof parsed === "object"
          ? JSON.stringify(parsed, null, 2)
          : formatToolBody(res);
      return okText("patrol_update_hardware", body);
    },
  });

  pi.registerTool({
    name: "patrol_report",
    label: "patrol Report",
    description: "Generate report.md/txt for a session.",
    parameters: Type.Object({ session: Type.String() }),
    async execute(_id, params) {
      const res = await patrolCli(["report", "--session", params.session], 60_000);
      return okText("patrol_report", formatToolBody(res, 4000));
    },
  });
}
