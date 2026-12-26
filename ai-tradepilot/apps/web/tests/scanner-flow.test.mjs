import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import test from "node:test";
import { accountFixture, browserFixture } from "./browser-fixture.mjs";

test("Stock Scanner renders coverage, filters fixtures and saves configuration", { timeout: 120000 }, async (t) => {
  const date = "2026-11-27T05:00:00Z";
  let saved = false;
  const config = { universe: "nifty50", watchlist: ["DEMO1"], threshold: 65, alert_threshold: 80,
    min_turnover: 1000000, max_spread_bps: 35 };
  const fixture = (n, sector, classification, score) => ({
    key: `NSE_EQ|FIXTURE${n}`, symbol: `DEMO${n}`, name: `Synthetic stock ${n}`, sector,
    classification, status: "ready", reason: null, score, signal: null,
    evidence: { rsi: 64, ema: { "9": 200, "20": 180, "50": 170, "200": 150 } },
    components: { trend: 25, liquidity: 10 },
  });
  const { navigate, evaluate, waitFor, contains, send } = await browserFixture(t, async ({ route, request, reply }) => {
    if (route === "accounts/paper/summary") return reply(accountFixture);
    if (route === "agent/notifications/unread") return reply({ count: 0 });
    if (route === "scanner/configuration") {
      assert.equal(request.headers["x-csrf-token"], "fixture");
      assert.equal(request.method, "PUT");
      saved = true;
      return reply(config);
    }
    if (route === "scanner/signals") return reply([]);
    if (route === "scanner") return reply({
      configuration: config,
      latest: { cutoff: date, universe: "nifty50", scanned: 3, total: 3, failed: 0, stale: 0,
        stocks: [fixture(1, "Technology", "bullish", 85), fixture(2, "Financial Services", "bearish", 79),
          fixture(3, "Technology", "neutral", 0)],
        threshold: 65, sectors: { Technology: 1.21, "Financial Services": -0.5 },
        unresolved: [], quote_error: null, quotes_verified: 3, benchmark_error: null },
      worker: { status: "ok", heartbeat: date }, heartbeat_overdue: false,
      last_success: date, watchlist: ["DEMO1"],
    });
    return reply({}, 404);
  });
  await send("Emulation.setDeviceMetricsOverride", { width: 1366, height: 1060, deviceScaleFactor: 1, mobile: false });
  await navigate("/stock-scanner");
  await waitFor(contains("Ranked stocks") + " && " + contains("3 of 3"));
  await evaluate(`[...document.querySelectorAll(".scanner-heatmap button")].find(node => node.textContent.includes("Technology")).click()`);
  await waitFor('document.querySelectorAll(".scanner-results li").length === 2');
  await evaluate('document.querySelector(".scanner-results button").click()');
  await waitFor(contains("Synthetic stock 1") + " && " + contains("liquidity points"));
  await evaluate('document.querySelector(".scanner-form button[type=submit], .scanner-form button.primary").click()');
  await waitFor(contains("Saved for the next scan."));
  assert(saved);
  const dir = process.env.SCANNER_SCREENSHOT_DIR;
  if (dir) {
    await mkdir(dir, { recursive: true });
    const desktop = await send("Page.captureScreenshot", { format: "png" });
    await writeFile(join(dir, "stock-scanner-desktop.png"), Buffer.from(desktop.data, "base64"));
  }
  await send("Emulation.setDeviceMetricsOverride", { width: 820, height: 1100, deviceScaleFactor: 1, mobile: false });
  await waitFor("document.documentElement.scrollWidth <= 820");
  await send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  await waitFor("document.documentElement.scrollWidth <= 390");
  if (dir) {
    const mobile = await send("Page.captureScreenshot", { format: "png" });
    await writeFile(join(dir, "stock-scanner-mobile.png"), Buffer.from(mobile.data, "base64"));
  }
});
