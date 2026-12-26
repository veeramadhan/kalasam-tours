import assert from "node:assert/strict";
import test from "node:test";
import { accountFixture, browserFixture } from "./browser-fixture.mjs";

test("Agent controls reflect authenticated backend state and preserve execution blocking", { timeout: 120000 }, async (t) => {
  let mode = "disabled";
  let queued = false;
  const config = { indexes: ["nifty", "bank-nifty"], interval: "15m", strategies: ["ema"],
    horizons: [1, 3], options_minutes: 30, premarket_minutes: 15, retention_days: 30 };
  const status = () => ({
    mode, state: mode === "running" ? "starting" : mode, config,
    scheduled: true, health: "healthy", last_successful_cycle: "2026-11-27T04:16:00Z",
    cloud_coverage: {
      date: "2026-11-27", calendar_verified: true,
      research: { expected: 8, session_total: 50, completed: 7, on_time: 5, late: 1, missed: 1, recovered: 1 },
      telegram: { expected: 4, session_total: 28, sent: 3, failed: 0, pending: 1, missing: 0,
        delayed: 1, max_delay_seconds: 360, coverage_percent: 75 },
    },
  });
  const { navigate, evaluate, waitFor, contains } = await browserFixture(t, async ({ route, request, reply }) => {
    if (route === "accounts/paper/summary") return reply(accountFixture);
    if (route === "agent/status") return reply(status());
    if (route === "agent/permission") return reply({ eligible: false, reason: "unverified_depth",
      checks: { automatic_entries: "disabled" } });
    if (route === "agent/telegram") return reply({
      enabled: true, health: "connected", sent: Number(queued), failed: 0,
      last_delivery: queued ? "2026-11-25T04:00:00Z" : null, next_update: "2026-11-25T04:15:00Z",
      history: queued ? [{ id: "b058d999-03b9-4bf5-92cf-b6e01c87701a", kind: "test",
        status: "sent", attempts: 1, created_at: "2026-11-25T04:00:00Z",
        delivered_at: "2026-11-25T04:00:00Z", error: null }] : [],
    });
    if (route === "agent/telegram/test") {
      assert.equal(request.headers["x-csrf-token"], "fixture");
      queued = true;
      return reply({ queued: true }, 202);
    }
    if (route === "agent/notifications/unread") return reply({ count: 0 });
    if (route.startsWith("agent/history/")) return reply([]);
    if (["agent/shadow", "agent/health"].includes(route)) return reply({});
    if (route.startsWith("agent/control/")) {
      assert.equal(request.headers["x-csrf-token"], "fixture");
      mode = { start: "running", pause: "paused", stop: "disabled" }[route.split("/").at(-1)];
      return reply(status());
    }
    return reply({}, 404);
  });
  const click = (name) => evaluate(`[...document.querySelectorAll("button")].find(node => node.textContent.trim() === ${JSON.stringify(name)}).click()`);
  await navigate("/agent");
  await waitFor(contains("RESEARCH MODE — AUTOMATIC EXECUTION DISABLED") + " && " + contains("Blocked · unverified depth"));
  await waitFor("document.querySelector('p[role=status]').textContent === 'disabled'");
  await waitFor(contains("Telegram Notifications") + " && " + contains("connected"));
  await waitFor(contains("Last successful cloud execution") + " && " +
    contains("Daily notification coverage") + " && " + contains("75%") + " && " + contains("7 / 8"));
  await click("Send Test Notification");
  await waitFor(contains("Test queued.") + " && " + contains("test · sent"));
  await click("Start research monitoring");
  await waitFor("document.querySelector('p[role=status]').textContent === 'starting'");
  await click("Pause");
  await waitFor("document.querySelector('p[role=status]').textContent === 'paused'");
  await click("Stop");
  await waitFor("document.querySelector('p[role=status]').textContent === 'disabled'");
});
