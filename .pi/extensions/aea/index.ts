/**
 * AEA as Pi tools — NL session path only (plan → approve → run).
 */
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "@sinclair/typebox";
import { spawn } from "node:child_process";
import * as fs from "node:fs";
import * as path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "../../..");
const AEA_SH = path.join(REPO_ROOT, "scripts", "aea.sh");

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

function aea(args: string[], timeoutMs = 120_000) {
  if (!fs.existsSync(AEA_SH)) {
    return Promise.resolve({
      code: 1,
      stdout: "",
      stderr: `missing ${AEA_SH}`,
    });
  }
  return runCmd(["bash", AEA_SH, ...args], { timeoutMs });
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
  const root = process.env.AEA_PROJECT_ROOT;
  return root && root.trim() ? path.resolve(root.trim()) : null;
}

function isPatrolMode(): boolean {
  return process.env.AEA_PATROL === "1";
}

function pathWithinBoundary(absPath: string, boundary: string): boolean {
  const rel = path.relative(boundary, absPath);
  return rel === "" || (!rel.startsWith("..") && !path.isAbsolute(rel));
}

const PATROL_TOOLS = ["aea_enqueue", "aea_plan_revise", "aea_report", "aea_plan_get"];

export default function aeaExtension(pi: ExtensionAPI) {
  const AEA_PROMPT =
    "\n\n# AEA\n" +
    "Only the NL session path: `aea_plan_start` → show plan to the human → " +
    "`aea_plan_revise` / `aea_plan_approve` → daemon / `aea_run_tick`.\n" +
    "Skills (experiment/upload) draft configs (whitelist, objective, …) into the plan for human review.\n" +
    "One **supervision task** = one session under `records/<session_id>/`.\n" +
    "Legacy `campaigns/*.yaml` / `aea tick --campaign` are removed.\n" +
    "\n## Patrol / explore rules (critical)\n" +
    "- When a run shows `next=await_pi`, call `aea_enqueue` with whitelist `override`s from that parent.\n" +
    "- Config changes MUST use `aea_enqueue` or `aea_plan_revise` (whitelist expansion); never shell-edit configs.\n" +
    "- Enqueue when queue has capacity (`queue_len < queue_capacity` in ops digest).\n" +
    "- New enqueue from the same parent **replaces** its pending queued siblings (latest hypothesis wins).\n" +
    "- If `enqueue_backpressure=true`, wait for runs to launch/finish — do not stack stale configs.\n" +
    "- Prefer `aea_enqueue` over shell hacks. Do not call `aea_run_tick` with `pi=true` from inside patrol (avoids recursion).\n";

  const PATROL_PROMPT =
    "\n\n## Patrol mode (AEA_PATROL=1)\n" +
    "- Only use: aea_enqueue, aea_plan_revise, aea_report, aea_plan_get.\n" +
    "- Do not use bash/write/edit to change experiment config; whitelist is the only config channel.\n" +
    "- File access is limited to AEA_PROJECT_ROOT when set.\n";

  pi.on("before_agent_start", async (event) => ({
    systemPrompt: event.systemPrompt + AEA_PROMPT + (isPatrolMode() ? PATROL_PROMPT : ""),
  }));

  pi.on("session_start", async () => {
    if (isPatrolMode() && typeof pi.setActiveTools === "function") {
      pi.setActiveTools(PATROL_TOOLS);
    }
  });

  // Patrol path sandbox: block read outside project root when boundary is set.
  if (isPatrolMode()) {
    const boundary = patrolBoundaryRoot();
    if (boundary) {
      pi.registerTool({
        name: "read",
        label: "read (AEA patrol sandbox)",
        description: "Read files under the experiment project root only (patrol mode).",
        parameters: Type.Object({
          path: Type.String(),
        }),
        async execute(_id, params, _signal, _onUpdate, ctx) {
          const abs = path.resolve(ctx.cwd, params.path);
          if (!pathWithinBoundary(abs, boundary)) {
            return okText(
              "read blocked",
              `Access denied: "${params.path}" is outside AEA_PROJECT_ROOT (${boundary}).`,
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
    }
  }

  pi.registerTool({
    name: "aea_skills",
    label: "AEA Skills",
    description: "List installed AEA skills.",
    parameters: Type.Object({}),
    async execute() {
      const res = await aea(["skills"], 30_000);
      return okText("aea_skills", (res.stdout + "\n" + res.stderr).trim());
    },
  });

  pi.registerTool({
    name: "aea_plan_start",
    label: "AEA Plan Start",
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
      const res = await aea(args, 60_000);
      return okText("aea_plan_start", (res.stdout + "\n" + res.stderr).trim());
    },
  });

  pi.registerTool({
    name: "aea_plan_revise",
    label: "AEA Plan Revise",
    description: "Revise draft plan with more natural language.",
    parameters: Type.Object({
      session: Type.String(),
      text: Type.String(),
      skill: Type.Optional(Type.String()),
    }),
    async execute(_id, params) {
      const args = ["plan", "revise", "--session", params.session, "--text", params.text];
      if (params.skill) args.push("--skill", params.skill);
      const res = await aea(args, 60_000);
      return okText("aea_plan_revise", (res.stdout + "\n" + res.stderr).trim());
    },
  });

  pi.registerTool({
    name: "aea_plan_approve",
    label: "AEA Plan Approve",
    description: "Approve plan after human review.",
    parameters: Type.Object({ session: Type.String() }),
    async execute(_id, params) {
      const res = await aea(["plan", "approve", "--session", params.session], 30_000);
      return okText("aea_plan_approve", (res.stdout + "\n" + res.stderr).trim());
    },
  });

  pi.registerTool({
    name: "aea_plan_get",
    label: "AEA Plan Get",
    description: "Show session plan summary (compact by default).",
    parameters: Type.Object({
      session: Type.String(),
      full: Type.Optional(Type.Boolean({ description: "Return complete plan JSON and plan_md" })),
    }),
    async execute(_id, params) {
      const args = ["plan", "get", "--session", params.session];
      if (params.full) args.push("--full");
      const res = await aea(args, 30_000);
      return okText("aea_plan_get", formatToolBody(res));
    },
  });

  pi.registerTool({
    name: "aea_run_tick",
    label: "AEA Run Tick",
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
      const res = await aea(args, 300_000);
      return okText("aea_run_tick", formatToolBody(res));
    },
  });

  pi.registerTool({
    name: "aea_enqueue",
    label: "AEA Enqueue",
    description:
      "Enqueue a whitelist explore run from a parent run_id when queue has capacity. " +
      "Replaces pending queued siblings from the same parent. Use when next=await_pi.",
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
      const res = await aea(args, 60_000);
      const parsed = tryParseJson(res.stdout);
      const body =
        parsed && typeof parsed === "object"
          ? JSON.stringify(parsed, null, 2)
          : formatToolBody(res);
      return okText("aea_enqueue", body);
    },
  });

  pi.registerTool({
    name: "aea_report",
    label: "AEA Report",
    description: "Generate report.md/txt for a session.",
    parameters: Type.Object({ session: Type.String() }),
    async execute(_id, params) {
      const res = await aea(["report", "--session", params.session], 60_000);
      return okText("aea_report", formatToolBody(res, 4000));
    },
  });
}
