import assert from "node:assert/strict";
import test from "node:test";
import { browserFixture } from "./browser-fixture.mjs";

const syncId = "3d8a0d75-70a1-4b9b-abd5-428af5d6db0a";
const runId = "475f2842-c5bd-461f-9edd-742ef2fb4d91";
const day = "2025-07-01";
const parameters = { stop_atr: "1", target_r: "2", opening_bars: 2, rsi_threshold: 35 };
const metrics = {
  initial_capital: "10000.00", final_capital: "9999.75", gross_pnl: "0.00", net_pnl: "-0.25",
  return: "-0.000025", total_trades: 1, wins: 0, losses: 1, win_rate: "0",
  average_win: null, average_loss: "-0.25", profit_factor: "0", expectancy: "-0.25",
  max_drawdown: "0.25", sharpe: null, sortino: null, charges: "0.25", consecutive_losses: 1,
  risk_rejections: {}, regimes: { above_ema50: { trades: 1, net: "-0.25" } },
};

test("Strategy Lab synchronizes history, cancels jobs, runs and displays held-out research", { timeout: 120000 }, async (t) => {
  let sync;
  let run;
  let coverage = 0;

  async function bodyOf(request) {
    assert.equal(request.headers["x-csrf-token"], "fixture");
    const chunks = [];
    for await (const chunk of request) chunks.push(chunk);
    return JSON.parse(Buffer.concat(chunks));
  }

  const makeJob = (id, kind, config) => ({
    id, kind, config, progress: 15, status: "running", error: null, cancel_requested: false,
  });
  const { navigate, evaluate, select, contains, waitFor } = await browserFixture(t, async ({ route, url, request, reply }) => {
    switch (route) {
      case "research/strategies": return reply([{
        slug: "ema", name: "EMA trend continuation", entry: "EMA recross", exit: "Close below EMA20",
        requires: "50 bars", parameters, version: 1, index_supported: true,
      }]);
      case "research/coverage": return reply({
        window: Object.fromEntries(url.searchParams), complete_days: coverage,
        stored_bars: coverage * 25, options_available: false, days: [{ day, status: "incomplete", missing: 1 }],
      });
      case "research/jobs": return reply([run, sync].filter(Boolean));
      case "research/sync": {
        sync = makeJob(syncId, "sync", await bodyOf(request));
        return reply(sync, 202);
      }
      case `research/jobs/${syncId}/cancel`:
        await bodyOf(request);
        sync.status = "cancelled";
        sync.cancel_requested = true;
        coverage = 15;
        return reply(sync);
      case "research/backtests": {
        const body = await bodyOf(request);
        assert.equal(body.mode, "index");
        assert.equal(body.capital, "10000");
        assert.equal(body.strategy, "ema");
        run = { ...makeJob(runId, "backtest", body), status: "completed", progress: 100 };
        return reply(run, 202);
      }
      case `research/backtests/${runId}/results`: return reply({
        metrics, data_fingerprint: "test-data", engine_version: 1, warnings: ["Modeled fills"],
        excluded_sessions: [], daily: [{ day, return: "-0.000025" }],
        monthly: [{ month: "2025-07", opening: "10000", ending: "9999.75", return: "-0.000025" }],
        segments: [{ label: "Held-out test", start: day, end: day, metrics }],
        walk_forward: [], sensitivity: [], comparison: [],
      });
      case `research/backtests/${runId}/equity`: return reply([{ day, equity: "9999.75", drawdown: "0.25" }]);
      case `research/backtests/${runId}/trades`: return reply([{
        sequence: 1, day, entry_at: "2025-07-01T06:00:00Z", exit_bar_at: "2025-07-01T07:00:00Z",
        entry_price: "100", exit_price: "100", units: "1", gross: "0", charges: ".25",
        net: "-.25", reason: "session_close", regime: "above_ema50",
      }]);
      default: return reply({}, 404);
    }
  });

  const button = (name) => `[...document.querySelectorAll("button")].find(node => node.textContent.trim() === ${JSON.stringify(name)})`;
  const click = (name) => evaluate(`${button(name)}.click()`);
  await navigate("/strategy-lab");
  await waitFor(contains("0 complete sessions"));
  assert(await evaluate(`${button("Run Backtest")}.disabled`));
  await select("Research mode", "options");
  await waitFor(contains("Options P&L is unavailable"));
  assert(await evaluate(`${button("Run Backtest")}.disabled`));
  await select("Research mode", "index");
  await click("Synchronize history");
  await waitFor(contains("History sync · nifty · running · 15%"));
  await click("Cancel job");
  await waitFor(contains("History sync · nifty · cancelled") + " && " + contains("15 complete sessions"));
  await click("Run Backtest");
  await waitFor(contains("Held-out Performance") + " && " + contains("9,999.75"));
  await waitFor(contains("session close") + " && " + contains("Monthly Performance"));
  assert(await evaluate(`document.querySelector('a[href="/api/v1/research/backtests/${runId}/export.csv"]') !== null`));
});
