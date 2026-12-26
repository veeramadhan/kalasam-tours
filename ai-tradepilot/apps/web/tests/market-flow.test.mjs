import assert from "node:assert/strict";
import test from "node:test";
import { setTimeout as delay } from "node:timers/promises";
import { accountFixture, browserFixture } from "./browser-fixture.mjs";

const observed = "2026-11-24T12:00:00+05:30";
const received = "2026-11-24T06:45:02Z";
const expiries = ["2026-11-26", "2026-12-03"];
const leg = {
  instrument_key: "fixture", last_price: "123.45", bid: "122.5", ask: "124",
  open_interest: "123456", lot_size: 65, iv: "12.3", delta: "0.51",
  gamma: "0.0003", theta: "-4.12", vega: "8.76",
};

test("Overview, Market Intelligence and Options Chain integrate through the frontend proxy", { timeout: 120000 }, async (t) => {
  const requests = [];
  const { send, navigate, evaluate, waitFor, click, select, contains } = await browserFixture(t, async ({ route, url, reply }) => {
    const index = url.searchParams.get("index");
    const interval = url.searchParams.get("interval");
    const expiry = url.searchParams.get("expiry");
    switch (route) {
      case "accounts/paper/summary": return reply(accountFixture);
      case "market/overview": {
        requests.push([route, index, interval]);
        await delay(500);
        const bank = index === "bank-nifty";
        const price = bank ? "52123.25" : "24123.75";
        const close = { "5m": "23456.78", "15m": "23567.89", "1h": "23678.91" }[interval];
        const missingTimestamp = bank && interval === "5m";
        return reply({
          source: bank && interval === "1h" ? "offline" : "upstox",
          session: bank ? "closed" : "open",
          stream: bank ? "disconnected" : "connected",
          quote: { instrument_key: index, price, observed_at: missingTimestamp ? null : observed, received_at: received },
          quote_quality: missingTimestamp ? "missing_timestamp" : bank ? "stale" : "fresh", quote_error: null,
          candles: [{ observed_at: observed, open: close, high: close, low: close, close, volume: null }],
          candle_error: missingTimestamp ? "disconnected" : null,
          candle_freshness: missingTimestamp ? "delayed" : "latest_completed",
          candle_completed_at: received,
          candle_expected_at: missingTimestamp ? "2026-11-24T12:10:00+05:30" : received,
        });
      }
      case "market/instruments":
        requests.push([route, index]);
        return reply({ source: "upstox", expiries, error: null, instruments: [] });
      case "market/options":
        requests.push([route, index, expiry]);
        if (index === "bank-nifty") return reply({
          error: { code: "backend_error", message: "Chain API unavailable." },
        }, 503);
        return reply({
          source: "upstox", session: "closed", received_at: received, quality: "missing_timestamp", error: null,
          rows: [{ strike: expiry === expiries[0] ? "24100" : "24200", call: leg, put: null }],
        });
      default: return reply({}, 404);
    }
  });

  const chart = (text) => `document.querySelector(".chart-wrap[role=img]")?.ariaLabel.includes(${JSON.stringify(text)})`;

  await navigate("/dashboard");
  await waitFor(contains("Loading candles…"));
  await waitFor(chart("NIFTY 50 15m historical candlestick chart. Last close 23567.89"));
  await waitFor(["24,123.75", "52,123.25", "IST", "Stale quote", "Market open", "verified Upstox depth required"].map(contains).join(" && "));
  await click('[aria-label="Index"] button:nth-child(2)');
  await waitFor(["Market closed", "Stream disconnected"].map(contains).join(" && "));
  await click('[aria-label="Timeframe"] button:first-child');
  const disconnected = ["The Upstox connection is unavailable.", "Source timestamp unavailable", "Received"];
  await waitFor(disconnected.map(contains).join(" && ") + " && " +
    contains("Expected completion") + " && " + chart("BANK NIFTY 5m historical candlestick chart"));
  await click('[aria-label="Timeframe"] button:last-child');
  await waitFor(contains("backend is in offline mode") + ' && !document.querySelector(".chart-wrap canvas")');
  await click('[aria-label="Index"] button:first-child');
  await waitFor(chart("NIFTY 50 1h historical candlestick chart. Last close 23678.91"));

  await navigate("/market-intelligence");
  await waitFor(chart("NIFTY 50 15m historical candlestick chart"));
  await click('[aria-label="Timeframe"] button:first-child');
  await waitFor(chart("NIFTY 50 5m historical candlestick chart. Last close 23456.78"));

  await navigate("/options-chain");
  await waitFor(["24100", "123.45", "123456", "0.51", "0.0003", "-4.12", "8.76", "12.3",
    "Source timestamp unavailable", "Market closed"].map(contains).join(" && "));
  assert(await evaluate(`document.querySelector(${JSON.stringify('[aria-label="Paper buy 24100 CE"]')}).disabled`));
  await select("Expiry", expiries[1]);
  await waitFor(contains("24200"));
  await send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  assert(await evaluate(`(() => {
    const table = document.querySelector('[aria-label="Options chain table"]');
    return table.scrollWidth > table.clientWidth && document.documentElement.scrollWidth === innerWidth;
  })()`));
  await select("Index", "bank-nifty");
  await waitFor(contains("Chain API unavailable.") + " && !" + contains("123.45"));

  for (const index of ["nifty", "bank-nifty"]) {
    for (const interval of ["5m", "15m", "1h"]) {
      assert(requests.some(([route, id, value]) => route === "market/overview" && id === index && value === interval));
    }
  }
  assert(requests.some(([route, index, expiry]) => route === "market/options" && index === "nifty" && expiry === expiries[1]));
});
