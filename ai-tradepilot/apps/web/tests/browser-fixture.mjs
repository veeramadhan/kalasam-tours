import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { cp, mkdtemp, rm, symlink } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";

const app = fileURLToPath(new URL("..", import.meta.url));

export const accountFixture = {
  mode: "paper", currency: "INR", initial_capital: "10000.00", cash_balance: "10000.00",
  available_cash: "10000.00", reserved_buying_power: "0.00", position_market_value: "0.00",
  equity: "10000.00", realized_pnl: "0.00", unrealized_pnl: "0.00", daily_pnl: "0.00", charges: "0.00",
  remaining_daily_risk: "200.00", open_positions: 0, mark_at: null, entry_block: null,
  killed: false, execution_depth_supported: false,
};

async function until(check, description, timeout = 20000) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    if (await check()) return;
    await delay(100);
  }
  assert.fail(description);
}

async function dispose(child) {
  if (child.exitCode !== null || child.signalCode !== null) return;
  const exited = once(child, "exit");
  child.kill();
  await exited;
}

export async function browserFixture(t, handle) {
  let failure;
  const temp = await mkdtemp(join(tmpdir(), "tradepilot-market-test-"));
  const workspace = join(temp, "web");
  let next;
  let chrome;
  let backend;
  t.after(async () => {
    try {
      await Promise.all([next && dispose(next), chrome && dispose(chrome)]);
    } finally {
      backend?.close();
      await rm(temp, { recursive: true, force: true });
    }
  });
  await Promise.all(
    ["src", "package.json", "next.config.ts", "tsconfig.json", "postcss.config.mjs"]
      .map((entry) => cp(join(app, entry), join(workspace, entry), { recursive: true })),
  );
  await symlink(join(app, "node_modules"), join(workspace, "node_modules"), "dir");

  backend = createServer(async (request, response) => {
    try {
    const url = new URL(request.url, "http://localhost");
    const route = url.pathname.slice("/api/v1/".length);
    const reply = (data, status = 200) => {
      response.writeHead(status, { "Content-Type": "application/json" });
      response.end(JSON.stringify(data));
    };
    if (request.headers.cookie !== "tradepilot_session=fixture") return reply({}, 401);
    if (route === "auth/session") return reply({ username: "tester", csrf_token: "fixture", expires_at: "2026-11-24T06:45:02Z" });
    if (route === "health/ready") return reply({ status: "ready" });
    await handle({ route, url, request, response, reply });
    } catch (error) {
      failure = error;
      response.writeHead(500).end();
    }
  });
  backend.listen(0, "127.0.0.1");
  await once(backend, "listening");

  next = spawn(process.execPath, [join(workspace, "node_modules/next/dist/bin/next"), "dev", "--webpack", "-H", "127.0.0.1", "-p", "0"], {
    cwd: workspace,
    env: { ...process.env, NEXT_TELEMETRY_DISABLED: "1", TRADEPILOT_API_ORIGIN: `http://127.0.0.1:${backend.address().port}` },
    stdio: ["ignore", "pipe", "pipe"],
  });
  let output = "";
  next.stdout.on("data", (chunk) => { output += chunk; });
  next.stderr.on("data", (chunk) => { output += chunk; });
  let base;
  await until(async () => {
    if (next.exitCode !== null) assert.fail(output);
    base = output.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0];
    return base && await fetch(base + "/api/v1/health/ready", {
      headers: { Cookie: "tradepilot_session=fixture" },
    }).then((response) => response.ok, () => false);
  }, "Next did not start", 30000);

  chrome = spawn(process.env.CHROME_BIN ?? "google-chrome", [
    "--headless", "--disable-background-networking", "--disable-dev-shm-usage", "--remote-debugging-pipe",
    `--user-data-dir=${join(temp, "chrome")}`, "about:blank",
  ], { stdio: ["ignore", "ignore", "inherit", "pipe", "pipe"] });
  const pending = new Map();
  const exceptions = [];
  let buffer = "";
  let id = 0;
  chrome.stdio[4].setEncoding("utf8").on("data", (chunk) => {
    buffer += chunk;
    const messages = buffer.split("\0");
    buffer = messages.pop();
    for (const message of messages) {
      const reply = JSON.parse(message);
      if (reply.method === "Runtime.exceptionThrown") {
        exceptions.push(reply.params.exceptionDetails.exception?.description ?? reply.params.exceptionDetails.text);
      }
      pending.get(reply.id)?.(reply);
      pending.delete(reply.id);
    }
  });
  async function cdp(method, params = {}, sessionId) {
    const messageId = ++id;
    const result = new Promise((resolve) => pending.set(messageId, resolve));
    chrome.stdio[3].write(JSON.stringify({ id: messageId, method, params, sessionId }) + "\0");
    const reply = await result;
    assert(!reply.error, JSON.stringify(reply.error));
    return reply.result;
  }

  const { targetInfos } = await cdp("Target.getTargets");
  const { sessionId } = await cdp("Target.attachToTarget", {
    targetId: targetInfos.find(({ type }) => type === "page").targetId, flatten: true,
  });
  const send = (method, params) => cdp(method, params, sessionId);
  await send("Runtime.enable");
  await send("Network.setCookie", {
    name: "tradepilot_session", value: "fixture", url: base, httpOnly: true,
  });

  async function evaluate(expression) {
    const reply = await send("Runtime.evaluate", { expression, returnByValue: true });
    assert(!reply.exceptionDetails, reply.exceptionDetails?.exception?.description);
    return reply.result.value;
  }

  const waitFor = (expression) => until(() => {
    if (failure) throw failure;
    assert.deepEqual(exceptions, [], "Unhandled browser exceptions");
    return evaluate(expression);
  }, expression);
  const click = (selector) => evaluate(`document.querySelector(${JSON.stringify(selector)}).click()`);
  const select = (label, value) => evaluate(`(() => {
    const select = document.querySelector(${JSON.stringify(`select[aria-label="${label}"]`)});
    select.value = ${JSON.stringify(value)};
    select.dispatchEvent(new Event("change", { bubbles: true }));
  })()`);
  const contains = (text) => `document.body?.innerText.includes(${JSON.stringify(text)})`;
  const navigate = (path) => send("Page.navigate", { url: base + path });
  return { send, navigate, evaluate, waitFor, click, select, contains };
}
