# AI TradePilot

Phase 1 is a local Next.js research terminal. It reproduces the approved dark-navy design with ten independently routed workspaces, a synthetic candlestick chart, browser-local demo risk preferences, and offline analyst examples. The reference HTML is in `reference/`.

## Run on Ubuntu

With Node.js 20.9 or newer and npm available, run these commands from the repository root.

```bash
cd apps/web
npm ci
npm run lint
npm run typecheck
npm run build
npm start
```

Open `http://127.0.0.1:3000/dashboard`. For development with hot reload, run `npm run dev` instead of `npm start`. The server binds to loopback.

The demo chart uses synthetic prices and volume. Timeframe and index controls select distinct fixtures. Options quotes, backtest results, and model performance show availability states. Order preview and stop controls give feedback about the offline workspace. Saved risk preferences apply to the settings demo. The dashboard displays the baseline account profile.

See [architecture](docs/ARCHITECTURE.md), [design migration](docs/DESIGN_MIGRATION.md), and the [implementation plan](docs/IMPLEMENTATION_PLAN.md). Phase 2 is pending approval.
