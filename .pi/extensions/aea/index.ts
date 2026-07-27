/**
 * AEA as Pi agent skills — ops backend only.
 * Thinking / exploration is done by the Pi agent itself (patrol timer wakes Pi).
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

export default function aeaExtension(pi: ExtensionAPI) {
  const AEA_PROMPT =
    "\n\n# AEA (periodic agent sessions + skills)\n" +
    "Prefer NL plan flow: `aea_plan_start` → revise → `aea_plan_approve` → `aea_run_tick` / run daemon.\n" +
    "Skills are selected from the user text (experiment, upload, …). Stay within the approved plan.\n" +
    "Legacy campaign tools still work: `aea_status`, `aea_tick`, `aea_enqueue`, `aea_gpu`.\n" +
    "Policy: whitelist config-only for experiments; record actions; do not kill mid-train.\n";

  pi.on("before_agent_start", async (event) => ({
    systemPrompt: event.systemPrompt + AEA_PROMPT,
  }));

  pi.registerTool({
    name: "aea_tick",
    label: "AEA Tick (ops)",
    description:
      "Refresh campaign metrics, fill idle GPUs from queue, write status.md. Does NOT call an LLM.",
    parameters: Type.Object({
      campaign: Type.String({ description: "Path to campaign YAML" }),
      dry_launch: Type.Optional(Type.Boolean()),
      sync: Type.Optional(Type.Boolean()),
    }),
    async execute(_id, params) {
      const args = ["tick", "--campaign", params.campaign];
      if (params.dry_launch) args.push("--dry-launch");
      if (params.sync) args.push("--sync");
      const res = await aea(args, 180_000);
      const body = (res.stdout + "\n" + res.stderr).trim();
      if (res.code !== 0) return okText("aea_tick failed", body || `exit ${res.code}`);
      return okText("aea_tick", body || "ok");
    },
  });

  pi.registerTool({
    name: "aea_status",
    label: "AEA Status",
    description: "Show campaign status and status.md head under records/.",
    parameters: Type.Object({
      campaign: Type.String({ description: "Path to campaign YAML" }),
    }),
    async execute(_id, params) {
      const res = await aea(["status", "--campaign", params.campaign], 60_000);
      const body = (res.stdout + "\n" + res.stderr).trim();
      if (res.code !== 0) return okText("aea_status failed", body);
      return okText("AEA status", body);
    },
  });

  pi.registerTool({
    name: "aea_enqueue",
    label: "AEA Enqueue Explore",
    description:
      "Enqueue a new config trial from a finished run (whitelist overrides only). Then call aea_tick to launch.",
    parameters: Type.Object({
      campaign: Type.String(),
      from_run: Type.String({ description: "Parent run_id" }),
      overrides: Type.Array(Type.String(), { description: "e.g. ['lr=0.02','width=16']" }),
      hypothesis: Type.Optional(Type.String()),
    }),
    async execute(_id, params) {
      const args = [
        "enqueue",
        "--campaign",
        params.campaign,
        "--from-run",
        params.from_run,
        "--hypothesis",
        params.hypothesis || "",
      ];
      for (const ov of params.overrides || []) {
        args.push("--override", ov);
      }
      const res = await aea(args, 60_000);
      const body = (res.stdout + "\n" + res.stderr).trim();
      if (res.code !== 0) return okText("aea_enqueue failed", body);
      return okText("aea_enqueue", body);
    },
  });

  pi.registerTool({
    name: "aea_gpu",
    label: "AEA GPU",
    description: "Query GPU idle/busy summary.",
    parameters: Type.Object({}),
    async execute() {
      const py = [
        "python3",
        "-c",
        "from aea.gpu import query_gpus; import json; print(json.dumps([g.__dict__ for g in query_gpus()], indent=2))",
      ];
      const res = await runCmd(py, { cwd: REPO_ROOT, timeoutMs: 20_000 });
      const body = (res.stdout + "\n" + res.stderr).trim();
      if (res.code !== 0) return okText("aea_gpu failed", body);
      return okText("GPUs", body);
    },
  });

  pi.registerTool({
    name: "aea_launch_dry",
    label: "AEA Dry Launch",
    description: "Ops tick with --dry-launch (skeleton only).",
    parameters: Type.Object({
      campaign: Type.String(),
    }),
    async execute(_id, params) {
      const res = await aea(["tick", "--campaign", params.campaign, "--dry-launch"], 180_000);
      const body = (res.stdout + "\n" + res.stderr).trim();
      if (res.code !== 0) return okText("aea_launch_dry failed", body);
      return okText("aea_launch_dry", body);
    },
  });

  // ---- Session / plan API (NL → approve → run) ----
  pi.registerTool({
    name: "aea_plan_start",
    label: "AEA Plan Start",
    description: "Draft a session plan from natural language (selects skills).",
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
    description: "Revise a draft plan with more natural language.",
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
    description: "Approve a session plan so it can run.",
    parameters: Type.Object({ session: Type.String() }),
    async execute(_id, params) {
      const res = await aea(["plan", "approve", "--session", params.session], 30_000);
      return okText("aea_plan_approve", (res.stdout + "\n" + res.stderr).trim());
    },
  });

  pi.registerTool({
    name: "aea_run_tick",
    label: "AEA Session Tick",
    description: "One scheduled wakeup for an approved session (skill on_tick).",
    parameters: Type.Object({
      session: Type.String(),
      pi: Type.Optional(Type.Boolean()),
    }),
    async execute(_id, params) {
      const args = ["run", "tick", "--session", params.session];
      if (params.pi) args.push("--pi");
      const res = await aea(args, 300_000);
      return okText("aea_run_tick", (res.stdout + "\n" + res.stderr).trim());
    },
  });

  pi.registerTool({
    name: "aea_report",
    label: "AEA Report",
    description: "Generate report.md/txt (+ optional canvas) for a session.",
    parameters: Type.Object({ session: Type.String() }),
    async execute(_id, params) {
      const res = await aea(["report", "--session", params.session], 60_000);
      return okText("aea_report", (res.stdout + "\n" + res.stderr).trim());
    },
  });

  pi.registerCommand("aea", {
    description: "AEA skills: /aea tick|status|gpu|enqueue  or plan/run via tools",
    handler: async (args, ctx) => {
      const parts = (args || "").trim().split(/\s+/).filter(Boolean);
      const sub = parts[0] || "help";
      if (sub === "help" || sub === "") {
        await ctx.ui.notify(
          "Usage:\n  /aea tick <campaign.yaml>\n  /aea status <campaign.yaml>\n  /aea gpu\n  Tools: aea_plan_start|revise|approve, aea_run_tick, aea_report",
          "info",
        );
        return;
      }
      if (sub === "gpu") {
        const res = await runCmd(
          [
            "python3",
            "-c",
            "from aea.gpu import query_gpus; import json; print(json.dumps([g.__dict__ for g in query_gpus()], indent=2))",
          ],
          { cwd: REPO_ROOT, timeoutMs: 20_000 },
        );
        await ctx.ui.notify((res.stdout || res.stderr).slice(0, 3500), res.code === 0 ? "info" : "error");
        return;
      }
      const campaign = parts[1];
      if (!campaign) {
        await ctx.ui.notify("campaign path required", "error");
        return;
      }
      if (sub === "status") {
        const res = await aea(["status", "--campaign", campaign], 60_000);
        await ctx.ui.notify((res.stdout || res.stderr).slice(0, 3500), res.code === 0 ? "info" : "error");
        return;
      }
      if (sub === "tick") {
        const res = await aea(["tick", "--campaign", campaign], 180_000);
        await ctx.ui.notify((res.stdout || res.stderr).slice(0, 3500), res.code === 0 ? "info" : "error");
        return;
      }
      await ctx.ui.notify(`unknown subcommand: ${sub}`, "error");
    },
  });
}
