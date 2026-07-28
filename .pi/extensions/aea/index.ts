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

export default function aeaExtension(pi: ExtensionAPI) {
  const AEA_PROMPT =
    "\n\n# AEA\n" +
    "Only the NL session path: `aea_plan_start` → show plan to the human → " +
    "`aea_plan_revise` / `aea_plan_approve` → `aea_run_tick` / daemon.\n" +
    "Skills (experiment/upload) draft configs (whitelist, objective, …) into the plan for human review.\n" +
    "Legacy `campaigns/*.yaml` / `aea tick --campaign` are removed.\n";

  pi.on("before_agent_start", async (event) => ({
    systemPrompt: event.systemPrompt + AEA_PROMPT,
  }));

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
    description: "Show session plan JSON.",
    parameters: Type.Object({ session: Type.String() }),
    async execute(_id, params) {
      const res = await aea(["plan", "get", "--session", params.session], 30_000);
      return okText("aea_plan_get", (res.stdout + "\n" + res.stderr).trim());
    },
  });

  pi.registerTool({
    name: "aea_run_tick",
    label: "AEA Run Tick",
    description: "One wakeup for an approved session.",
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
    description: "Generate report.md/txt for a session.",
    parameters: Type.Object({ session: Type.String() }),
    async execute(_id, params) {
      const res = await aea(["report", "--session", params.session], 60_000);
      return okText("aea_report", (res.stdout + "\n" + res.stderr).trim());
    },
  });
}
