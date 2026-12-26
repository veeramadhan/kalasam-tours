import assert from "node:assert/strict";
import test from "node:test";
import { accountFixture, browserFixture } from "./browser-fixture.mjs";

const time = "2026-11-24T06:45:02Z";
const expiry = "2026-11-26";
const contract = {
  instrument_key: "NSE_FO|100", last_price: "20.05", bid: "20.00", ask: "20.05",
  open_interest: "10000", iv: null, delta: null, gamma: null, theta: null, vega: null, lot_size: 65,
};
const risk = {
  killed: false, kill_reason: null, kill_at: null, spread_bps: 500, freshness_seconds: 5,
  slippage_ticks: 1, brokerage: "0.00", statutory_bps: 5, transaction_bps: 5,
  max_trade_risk: "100.00", daily_loss_threshold: "200.00", max_daily_entries: 3,
  max_open_positions: 1, automatic_entries: false,
};
const position = {
  id: "paper-position-1", instrument_key: contract.instrument_key, symbol: "NIFTY 24100 CE",
  quantity: 65, entry_price: "20.10", entry_fee: "1.31", mark: "20.00", marked_at: time,
  stop: "19.50", target: null, opened_at: time, exit_due_at: "2026-11-24T09:55:00Z",
  exit_required: null, closed_at: null, exit_price: null, exit_fee: null,
  net_pnl: null, exit_reason: null, notes: "", unrealized_pnl: "-7.81",
};

async function json(request) {
  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);
  return JSON.parse(Buffer.concat(chunks));
}

test("Paper order preview, confirmation, close, kill switch, journal and performance", { timeout: 120000 }, async (t) => {
  const orders = [];
  let open = false;
  let closed = false;
  let stale = true;
  let notes = "";
  let kill = { killed: false, kill_reason: null, kill_at: null };
  const order = (side, price, charges) => ({
    id: side, created_at: time, position_id: position.id, side,
    instrument_key: contract.instrument_key, status: "filled", quantity: 65, rejection: null,
    fill: { price, charges, quantity: 65, quote_at: time, executed_at: time },
  });
  const trade = () => ({
    ...position, closed_at: time, exit_price: "19.95", exit_fee: "1.30",
    exit_reason: "manual", net_pnl: "-12.36", notes, unrealized_pnl: null,
  });

  const { navigate, evaluate, waitFor, click, contains } = await browserFixture(t, async ({ route, request, reply }) => {
    if (request.method !== "GET") assert.equal(request.headers["x-csrf-token"], "fixture");
    switch (route) {
      case "accounts/paper/summary":
        return reply({ ...accountFixture, execution_depth_supported: true, killed: kill.killed,
          open_positions: Number(open), entry_block: kill.killed ? "kill_switch" : open ? "position_limit" : null });
      case "market/instruments": return reply({ source: "upstox", expiries: [expiry], error: null });
      case "market/options": return reply({
        source: "upstox", session: "open", received_at: time, quality: "missing_timestamp", error: null,
        rows: [{ strike: "24100", call: contract, put: null }],
      });
      case "paper/orders/preview": {
        assert.deepEqual(await json(request), { instrument_key: contract.instrument_key, quantity: 65, stop: "19.50", target: null });
        if (stale) return reply({ error: { code: "stale_quote", message: "Executable depth is stale." } }, 409);
        return reply({ lot_size: 65, quantity: 65, price: "20.10", charges: "1.31",
          estimated_cost: "1307.81", planned_risk: "44.15", quote_at: time });
      }
      case "paper/orders": {
        if (request.method === "GET") return reply(orders);
        const body = await json(request);
        assert.match(body.idempotency_key, /^[a-f\d-]{36}$/);
        assert(!open && !kill.killed);
        open = true;
        orders.push(order("BUY", "20.10", "1.31"));
        return reply(orders.at(-1));
      }
      case "paper/positions": return reply(open ? [position] : []);
      case "paper/positions/paper-position-1/close": {
        const body = await json(request);
        assert.match(body.idempotency_key, /^[a-f\d-]{36}$/);
        assert(open);
        open = false;
        closed = true;
        orders.push(order("SELL", "19.95", "1.30"));
        return reply(orders.at(-1));
      }
      case "paper/risk": return reply({ ...risk, ...kill });
      case "paper/risk/events": return reply([]);
      case "paper/kill-switch": {
        const body = await json(request);
        kill = { killed: body.active, kill_reason: body.reason, kill_at: time };
        return reply(kill);
      }
      case "paper/journal": return reply(closed ? [trade()] : []);
      case "paper/journal/paper-position-1": {
        notes = (await json(request)).notes;
        return reply(trade());
      }
      case "paper/performance": return reply({
        realized_pnl: "-12.36", unrealized_pnl: "0.00", charges: "2.61",
        closed_count: 1, win_rate: "0.00", average_win: null, average_loss: "-12.36",
        max_drawdown: "12.36", equity_history: [{
          day: "2026-11-24", opening_equity: "10000.00", closing_equity: "9987.64",
          drawdown: "12.36", entries: 1,
        }],
      });
      default: return reply({}, 404);
    }
  });
  const control = (label) => `[...document.querySelectorAll("button")].find(button => button.textContent.trim() === ${JSON.stringify(label)})`;
  const press = (label) => evaluate(`${control(label)}.click()`);
  const fill = (name, value) => evaluate(`document.querySelector(${JSON.stringify(`[name="${name}"]`)}).value = ${JSON.stringify(value)}`);

  await navigate("/options-chain");
  await waitFor(`document.querySelector(${JSON.stringify('[aria-label="Paper buy 24100 CE"]')})?.disabled === false`);
  await click('[aria-label="Paper buy 24100 CE"]');
  await waitFor('document.getElementById("paper-order-title")?.closest("dialog")?.open').catch(async (error) => {
    const browserState = await evaluate(`({
      button: document.querySelector('[aria-label="Paper buy 24100 CE"]')?.outerHTML,
      dialogs: [...document.querySelectorAll("dialog")].map(dialog => ({ open: dialog.open, title: dialog.getAttribute("aria-labelledby") })),
      body: document.body.innerText.slice(-700)
    })`);
    throw new Error(`${error.message} ${JSON.stringify(browserState)}`);
  });
  await fill("stop", "19.50");
  await press("Preview paper order");
  await waitFor(contains("Executable depth is stale."));
  assert.equal(await evaluate(`Boolean(${control("Confirm simulated buy")})`), false);
  stale = false;
  await press("Preview paper order");
  await waitFor(contains("Planned risk"));
  await press("Confirm simulated buy");
  await waitFor(contains("Simulated order filled."));

  await navigate("/paper-trading");
  await waitFor(contains("NIFTY 24100 CE") + " && " + contains("Close paper position"));
  await press("Close paper position");
  await waitFor(contains("Simulated exit filled.") + " && " + contains("No open paper positions."));

  await navigate("/risk-settings");
  await waitFor(contains("Block new entries"));
  await fill("reason", "Fixture freeze");
  await press("Block new entries");
  await waitFor(contains("Active · New entries blocked"));
  await navigate("/options-chain");
  const buyButton = JSON.stringify('[aria-label="Paper buy 24100 CE"]');
  await waitFor(contains("Paper entries blocked · kill switch") +
    ` && document.querySelector(${buyButton})?.disabled`);

  await navigate("/trade-journal");
  await waitFor(contains("manual"));
  await fill("notes", "Tested simulated exit");
  await press("Save notes");
  await waitFor(contains("Notes saved."));
  assert.equal(notes, "Tested simulated exit");

  await navigate("/performance");
  await waitFor(contains("Daily Equity History (IST)") + " && " + contains("9,987.64"));
});
