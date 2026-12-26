import assert from "node:assert/strict";
import test from "node:test";
import { setTimeout as delay } from "node:timers/promises";
import { accountFixture, browserFixture } from "./browser-fixture.mjs";

const thread = "ab58d999-03b9-4bf5-92cf-b6e01c87701a";
const runId = "ab58d999-03b9-4bf5-92cf-b6e01c87701b";
const message = "ab58d999-03b9-4bf5-92cf-b6e01c87701c";
const stamp = "2026-11-24T08:00:00+05:30";
const context = { instrument: "NIFTY 50", index: "nifty", interval: "15m", session: "closed",
  source: "upstox", freshness: "last_observation_stale", checked_at: stamp, quote_at: stamp,
  candle_at: stamp,
  facts: [{ id: "execution", topic: "risk", text: "Execution is ineligible: unverified_depth.",
    source: "Paper risk gate", as_of: stamp }],
};
const section = { topic: "risk", title: "Paper risk and execution",
  markdown: "### Paper risk and execution\n- Execution is ineligible: unverified_depth.",
  sources: [{ label: "Paper risk gate", as_of: stamp }],
};

test("Analyst streams grounded output, reloads conversation, and stops generation", { timeout: 120000 }, async (t) => {
  let conversation;
  let messages = [];
  let cancel = false;
  let slow = false;
  const { navigate, evaluate, waitFor, contains } = await browserFixture(t, async ({ route, request, response, reply }) => {
    if (request.method !== "GET") assert.equal(request.headers["x-csrf-token"], "fixture");
    if (route === "accounts/paper/summary") return reply(accountFixture);
    if (route === "analyst/health") return reply({ status: "ready", models: ["qwen3:4b"], default: "qwen3:4b" });
    if (route === "analyst/context") return reply(context);
    if (route === "analyst/conversations") {
      if (request.method === "GET") return reply(conversation ? [conversation] : []);
      conversation = { id: thread, title: "Market research", updated_at: stamp, created_at: stamp };
      return reply(conversation, 201);
    }
    if (route.endsWith("/messages")) return reply(messages);
    if (route.endsWith("/cancel")) {
      cancel = true;
      return reply({ status: "running", cancel_requested: true });
    }
    if (route.endsWith("/chat") || route === "analyst/reports") {
      const write = (event) => response.write(JSON.stringify(event) + "\n");
      response.writeHead(200, { "Content-Type": "application/x-ndjson" });
      write({ type: "started", generation_id: runId });
      write({ type: "context", context });
      write({ type: "progress", phase: "ollama" });
      if (slow) {
        for (let i = 0; i < 100 && !cancel; i++) await delay(50);
        assert(cancel, "Cancel request did not reach backend");
        write({ type: "done", status: "cancelled" });
      } else {
        await delay(400);
        write({ type: "section", ...section });
        if (route.endsWith("/chat")) messages = [{ id: message, role: "assistant", created_at: stamp,
          content: section.markdown, metadata: { model: "qwen3:4b", sections: [section], status: "completed", timing: { generation_ms: 420 } } }];
        write({ type: "done", status: "completed", model: "qwen3:4b", timing: { generation_ms: 420 } });
      }
      response.end();
      return;
    }
    return reply({}, 404);
  });
  const button = (name) => `[...document.querySelectorAll("button")].find(node => node.textContent.trim() === ${JSON.stringify(name)})`;
  const click = (name) => evaluate(`${button(name)}.click()`);
  await navigate("/ai-analyst");
  await waitFor(contains("Ollama connected") + " && " + contains("Cross-index comparisons are unavailable."));
  await click("Preview market context");
  await waitFor(contains("Market Context Preview") + " && " + contains("Session closed"));
  await click("New conversation");
  await waitFor(contains("No messages yet."));
  await click("Why is paper execution blocked?");
  await click("Send question");
  await waitFor(contains("Paper risk and execution") + " && " + contains("Paper risk gate"));
  await navigate("/ai-analyst");
  await waitFor(contains("Paper risk and execution") + " && " + contains("Local analyst"));
  slow = true;
  await click("Generate market report");
  await waitFor(contains("Stop generation") + " && " + contains("Generating a response from verified evidence"));
  await click("Stop generation");
  await waitFor(contains("Generation stopped."));
  await navigate("/dashboard");
  await waitFor(contains("Local AI Market Analysis") + " && " + contains("Ollama connected"));
  assert(!await evaluate(contains("Paper risk and execution")));
  slow = false;
  await click("Generate NIFTY analysis");
  await waitFor(contains("Paper risk and execution") + " && " + contains("Session closed"));
  await waitFor(contains("Response generation took 0.4 s."));
});
