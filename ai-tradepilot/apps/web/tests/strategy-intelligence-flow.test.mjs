import test from "node:test";
import { accountFixture, browserFixture } from "./browser-fixture.mjs";

test("Strategy Intelligence renders evidence, outcomes, and research-only comparisons", { timeout: 120000 }, async (t) => {
  const metric = { scored: 4, correct: 3, accuracy: 0.75 };
  const comparison = {
    strategy: "always_up_v1", scanner_version: "nse-equity-rank-v1", horizon: 15,
    active: metric, shadow: { scored: 4, correct: 2, accuracy: 0.5 },
  };
  const report = {
    day: "2026-12-02", finalized: true, signals: 4, candidates: 5, first_quotes: 4,
    quotes_with_depth: 3, quotes_with_verified_depth: 2, bars_5m: 20, strategy_versions: { "nse-equity-rank-v1": 4 },
    decisions: { skipped: 5 }, reasons: { automatic_entries_inactive: 5 },
    outcomes: { "15:missing_observation": 1 },
    paper: { realized_pnl: "0.00", entries: 0, exit_unresolved: false, closed_trades: 0, expectancy_pnl: null },
    accuracy: [
      { dimension: "all", group: "all", horizon: 15, ...metric },
      { dimension: "score_band", group: "90–94", horizon: 15, ...metric },
      { dimension: "stock", group: "EXAMPLE", horizon: 15, ...metric },
    ],
    expectancy: [{ horizon: 15, observations: 2, net_pct: -0.3 }], shadow: [comparison],
  };
  const { navigate, evaluate, waitFor } = await browserFixture(t, async ({ route, reply }) => {
    if (route === "accounts/paper/summary") return reply(accountFixture);
    if (route === "agent/notifications/unread") return reply({ count: 0 });
    if (route === "strategy-intelligence") return reply({
      report, available_days: [report.day],
      validation: { status: "insufficient_sessions", sessions: 1, splits: [] },
    });
  });
  await navigate("/strategy-intelligence");
  await waitFor(`document.body.innerText.includes("75.0%")
    && document.body.innerText.includes("₹0.00")
    && document.body.innerText.includes("automatic entries inactive")
    && document.body.innerText.includes("always up v1")
    && document.body.innerText.includes("2 verified two-sided")`);
  await evaluate(`(() => {
    const field = Array.from(document.querySelectorAll("select")).find((item) =>
      Array.from(item.options).some((option) => option.value === "stock"));
    field.value = "stock";
    field.dispatchEvent(new Event("change", { bubbles: true }));
  })()`);
  await waitFor('document.body.innerText.includes("EXAMPLE")');
});
