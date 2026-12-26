import assert from "node:assert/strict";
import test from "node:test";

const base = process.env.TRADEPILOT_TEST_FRONTEND ?? "http://127.0.0.1:3000";
const username = process.env.TRADEPILOT_TEST_USERNAME;
const password = process.env.TRADEPILOT_TEST_PASSWORD;
const cloud = process.env.TRADEPILOT_TEST_CLOUD === "1";

test("frontend proxy login, private pages, CSRF, and logout", async () => {
  assert(username && password, "Provide credentials for a disposable integration user.");
  const api = (path, options) => fetch(`${base}/api/v1${path}`, options);
  const page = (path, headers) => fetch(base + path, { headers, redirect: "manual" });

  const privatePage = await page("/dashboard");
  assert.equal(privatePage.status, 307);
  assert.equal(privatePage.headers.get("location"), "/login");
  assert.equal((await page("/login")).status, 200);
  assert.equal((await api("/health/ready")).status, 200);
  assert.equal((await api("/market/overview?index=nifty")).status, 401);

  if (cloud) {
    const denied = await api("/auth/login", {
      method: "POST",
      headers: { Origin: "https://foreign.example.invalid", "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    assert.equal(denied.status, 403);
  }
  const login = await api("/auth/login", {
    method: "POST",
    headers: { Origin: base, "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  assert.equal(login.status, 200);
  const setCookie = login.headers.get("set-cookie");
  assert.match(setCookie, /HttpOnly/i);
  if (cloud) {
    assert.match(setCookie, /^__Host-tradepilot_session=/);
    assert.match(setCookie, /; Secure(?:;|$)/i);
    assert.match(setCookie, /SameSite=strict/i);
    assert.doesNotMatch(setCookie, /; Domain=/i);
  }
  const Cookie = setCookie.split(";")[0];
  const headers = { Cookie, Origin: base };
  const session = await api("/auth/session", { headers });
  assert.equal(session.status, 200);
  const { csrf_token } = await session.json();
  const account = await api("/accounts/paper/summary", { headers });
  assert.equal(account.status, 200);
  assert.equal((await account.json()).cash_balance, "10000.00");

  const overview = await api("/market/overview?index=nifty&interval=15m", { headers });
  assert.equal(overview.status, 200);
  const market = await overview.json();
  assert(["offline", "upstox"].includes(market.source));
  const instruments = await api("/market/instruments?index=nifty", { headers });
  assert.equal(instruments.status, 200);
  const catalog = await instruments.json();
  assert.equal(catalog.source, market.source);
  if (market.source === "offline") {
    assert.equal(market.quote_quality, "demo");
    assert(market.candles.length > 0);
    const chain = await api(`/market/options?index=nifty&expiry=${catalog.expiries[0]}`, { headers });
    assert.equal(chain.status, 200);
    const options = await chain.json();
    assert.equal(options.source, "offline");
    assert.equal(options.quality, "demo");
    assert(options.rows[0].call.lot_size > 0);
  }


  for (const [pathname, title] of Object.entries({
    dashboard: "Market Overview", "market-intelligence": "Market Intelligence",
    "ai-signals": "AI Signals", "options-chain": "Options Chain", "strategy-lab": "Strategy Lab",
    "paper-trading": "Paper Trades", performance: "Performance Analytics",
    "trade-journal": "Trade Journal", "risk-settings": "Risk Settings", "ai-analyst": "AI Analyst",
  })) {
    const response = await page(`/${pathname}`, headers);
    assert.equal(response.status, 200, pathname);
    assert.match(await response.text(), new RegExp(`<h1[^>]*>${title}</h1>`));
  }

  if (cloud) {
    const protectedHeaders = { ...headers, "X-CSRF-Token": csrf_token, "Content-Type": "application/json" };
    for (const path of ["/paper/orders", "/agent/control/start", "/agent/telegram/test"]) {
      assert.equal((await api(path, { method: "POST", headers: protectedHeaders, body: "{}" })).status, 403);
    }
    assert.equal((await page("/dashboard", headers)).status, 200);
    assert.equal((await api("/auth/session", { headers })).status, 200);
  }
  assert.equal((await api("/auth/logout", { method: "POST", headers })).status, 403);
  assert.equal((await api("/auth/logout", {
    method: "POST", headers: { ...headers, "X-CSRF-Token": csrf_token },
  })).status, 204);
  assert.equal((await api("/auth/session", { headers })).status, 401);
  assert.equal((await page("/dashboard", headers)).status, 307);
});
