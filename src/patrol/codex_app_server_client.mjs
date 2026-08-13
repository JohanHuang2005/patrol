#!/usr/bin/env node

const [endpoint, threadId] = process.argv.slice(2);
const prompt = await readStdin();

function result(status, detail = "", decision = undefined) {
  const value = { status };
  if (detail) value.detail = detail.slice(0, 1000);
  if (decision !== undefined) value.decision = decision;
  process.stdout.write(`${JSON.stringify(value)}\n`);
}

function assertInputs() {
  const url = new URL(endpoint);
  if (url.protocol !== "ws:" || !["127.0.0.1", "localhost"].includes(url.hostname)) {
    throw new Error("connection endpoint must be loopback ws://");
  }
  if (!threadId || !prompt.trim()) throw new Error("endpoint, thread ID, and prompt are required");
}

async function readStdin() {
  let value = "";
  process.stdin.setEncoding("utf8");
  for await (const chunk of process.stdin) value += chunk;
  return value;
}

class Client {
  constructor(url) {
    this.socket = new WebSocket(url);
    this.nextId = 1;
    this.pending = new Map();
    this.notifications = [];
    this.waiters = [];
    this.agentText = "";
    this.socket.addEventListener("message", (event) => this.onMessage(event.data));
  }

  async open() {
    await new Promise((resolve, reject) => {
      this.socket.addEventListener("open", resolve, { once: true });
      this.socket.addEventListener("error", reject, { once: true });
    });
    await this.request("initialize", {
      clientInfo: {
        name: "patrol-codex-bridge",
        title: "Patrol Codex Bridge",
        version: "1",
      },
    });
    this.notify("initialized", {});
  }

  request(method, params) {
    const id = this.nextId++;
    const promise = new Promise((resolve, reject) => this.pending.set(id, { resolve, reject }));
    this.socket.send(JSON.stringify({ method, id, params }));
    return promise;
  }

  notify(method, params) {
    this.socket.send(JSON.stringify({ method, params }));
  }

  onMessage(raw) {
    const message = JSON.parse(String(raw));
    if (message.id !== undefined && (message.result !== undefined || message.error !== undefined)) {
      const pending = this.pending.get(message.id);
      if (!pending) return;
      this.pending.delete(message.id);
      if (message.error !== undefined) {
        pending.reject(new Error(message.error.message ?? "App Server error"));
      } else {
        pending.resolve(message.result);
      }
      return;
    }
    if (message.id !== undefined && typeof message.method === "string") {
      this.socket.send(
        JSON.stringify({
          id: message.id,
          error: { code: -32601, message: "Bridge does not handle interactive requests" },
        }),
      );
      return;
    }
    if (message.method === "item/agentMessage/delta") {
      this.agentText += message.params?.delta ?? "";
    }
    if (typeof message.method === "string") {
      const matches = this.waiters.filter((waiter) => waiter.predicate(message));
      this.waiters = this.waiters.filter((waiter) => !matches.includes(waiter));
      if (matches.length === 0) this.notifications.push(message);
      for (const waiter of matches) waiter.resolve(message);
    }
  }

  waitFor(predicate) {
    const buffered = this.notifications.findIndex(predicate);
    if (buffered >= 0) return Promise.resolve(this.notifications.splice(buffered, 1)[0]);
    return new Promise((resolve) => this.waiters.push({ predicate, resolve }));
  }

  close() {
    this.socket.close();
  }
}

let client;
try {
  assertInputs();
  client = new Client(endpoint);
  await client.open();
  const resumed = await client.request("thread/resume", { threadId });
  const threadStatus = resumed.thread?.status?.type;
  if (threadStatus !== "idle") {
    result("busy", `thread is ${threadStatus ?? "not idle"}`);
  } else if (resumed.thread?.canAcceptDirectInput === false) {
    result("busy", "thread does not accept direct input");
  } else {
    const started = await client.request("turn/start", {
      threadId,
      input: [{ type: "text", text: prompt }],
      outputSchema: {
        type: "object",
        properties: {
          action: { enum: ["continue", "wait_user"] },
          message: { type: "string", minLength: 1, maxLength: 4000 },
        },
        required: ["action", "message"],
        additionalProperties: false,
      },
    });
    const turnId = started.turn.id;
    const completed = await client.waitFor(
      (event) =>
        event.method === "turn/completed" &&
        event.params?.threadId === threadId &&
        event.params?.turn?.id === turnId,
    );
    if (completed.params.turn.status !== "completed") {
      result("retryable", `turn ended with status ${completed.params.turn.status}`);
    } else {
      const decision = JSON.parse(client.agentText.trim());
      if (
        !["continue", "wait_user"].includes(decision.action) ||
        typeof decision.message !== "string" ||
        !decision.message.trim()
      ) {
        throw new Error("turn returned an invalid decision");
      }
      result("delivered", "", decision);
    }
  }
} catch (error) {
  const detail = String(error?.message ?? error);
  if (detail.includes("active") || detail.includes("not idle")) {
    result("busy", detail);
  } else if (
    detail.includes("thread not found") ||
    detail.includes("no rollout found") ||
    detail.includes("Unauthorized") ||
    detail.includes("Forbidden")
  ) {
    result("permanent", detail);
  } else {
    result("retryable", detail);
  }
} finally {
  client?.close();
}
