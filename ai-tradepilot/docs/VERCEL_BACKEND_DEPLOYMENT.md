# Phase 14A · Separate Vercel FastAPI backend

The frontend uses two API paths. The browser calls same-origin `/api/v1/*`. The Next.js proxy forwards TradePilot cookies, the request Origin and the CSRF header, and returns the backend's session Set-Cookie verbatim. Server-rendered layouts and pages call the same upstream directly and forward the TradePilot session cookie. Both paths use `TRADEPILOT_API_ORIGIN` and the optional server-only protection bypass header. A 401 from TradePilot redirects the protected layout to login. Other failures can produce the reported “Workspace unavailable” screen. The old loopback fallback on Vercel was one possible cause. GitHub's successful storage run validates its worker connection, while the Vercel API uses separate settings and a different role.

## 1. Create protected previews

1. In Vercel, create a separate backend project from the same Git repository. Set **Root Directory** to `apps/api` and **Framework Preset** to FastAPI. Leave the build and output overrides unset. The project uses Python 3.12 and exports `vercel_app:app` through `pyproject.toml`. Its function configuration includes the Alembic files used for readiness. [Vercel FastAPI guide](https://vercel.com/docs/frameworks/backend/fastapi)
2. Enable Vercel Authentication for both projects' Preview deployments. Use an approved preview branch, for example `phase14a-vercel-preview`, and identify the frontend's stable protected branch alias. Use that exact HTTPS origin, with no trailing slash, in the backend Preview environment. Leave production application access disabled while configuring the projects.
3. The database owner should verify the existing `tradepilot_cloud_api` login and its grants against [grants.sql](../infrastructure/cloud/grants.sql). Migration `0009_scheduled_cloud` must already be applied. Set the pooler identity to `tradepilot_cloud_api.<project-ref>`. Use the exact Session pooler hostname from Supabase and the existing restricted API password. Never copy an admin or worker login into the backend environment. [Supabase session pooler](https://supabase.com/docs/guides/database/connecting-to-postgres)
4. In the **backend** project, enable **Protection Bypass for Automation**. Copy its generated value into the **frontend Preview** project as a sensitive, server-only variable named `TRADEPILOT_API_VERCEL_BYPASS`. Keep both previews protected. Use the backend preview HTTPS URL as the frontend's `TRADEPILOT_API_ORIGIN`. Avoid public deployment protection exceptions. [Vercel protection bypass](https://vercel.com/docs/deployment-protection/methods-to-bypass-deployment-protection/protection-bypass-automation)
5. Deploy the backend preview first with API access disabled and check readiness. After verifying protection and readiness, set backend Preview `TRADEPILOT_CLOUD_API_ENABLED=true` and redeploy it. Then rebuild the frontend preview with the two frontend variables. Use the stable preview alias when signing in. The exact frontend alias must match the backend's origin setting for login and logout.

## 2. Preview variables

Backend project, Preview scope:

| Variable | Example or source |
|---|---|
| `TRADEPILOT_ENVIRONMENT` | `production` even for Preview, to enforce secure cookies |
| `TRADEPILOT_RUNTIME_MODE` | `scheduled-cloud` |
| `TRADEPILOT_CLOUD_API_ENABLED` | `false` initially, then `true` for protected auth testing |
| `TRADEPILOT_FRONTEND_ORIGIN` | `https://tradepilot-web-preview.example.invalid` |
| `TRADEPILOT_POSTGRES_HOST` | `pooler.example.invalid` |
| `TRADEPILOT_POSTGRES_PORT` | `5432` for the shared Session pooler |
| `TRADEPILOT_POSTGRES_DATABASE` | `postgres`, or the database in the Connect panel |
| `TRADEPILOT_POSTGRES_USER` | `tradepilot_cloud_api.exampleprojectref` |
| `TRADEPILOT_POSTGRES_PASSWORD` | Sensitive. Exact restricted role password, at least 20 characters. Enter raw text. |
| `TRADEPILOT_POSTGRES_POOL` | `session` |
| `TRADEPILOT_POSTGRES_SSLMODE` | `verify-full` |
| `TRADEPILOT_POSTGRES_CA_CERT` | Sensitive. Paste the Supabase CA PEM, including header and footer, from Database Settings. |
| `TRADEPILOT_MARKET_PROVIDER` | `offline` for protected auth verification. Use `upstox` only with the optional sensitive `TRADEPILOT_UPSTOX_ANALYTICS_TOKEN`. |
| `TRADEPILOT_MARKET_STREAM_ENABLED` | `false` |
| `TRADEPILOT_TELEGRAM_ENABLED` | `false` |

The entrypoint validates the PEM, writes it into the function's private temporary directory, and sets the effective `postgres_sslrootcert` path. Vercel needs no separately configured `TRADEPILOT_POSTGRES_SSLROOTCERT` path. SQLAlchemy connects with hostname and CA verification and no application-side persistent connection pool. Startup uses the PostgreSQL login limiter and starts no Redis client, Ollama, market stream, research worker or paper monitor. Vercel API writes are limited to login and logout. Keep GitHub's `CLOUD_SCHEDULE_ENABLED` and `CLOUD_TELEGRAM_ENABLED` false or unset.

Frontend project, Preview scope:

| Variable | Example or source |
|---|---|
| `TRADEPILOT_API_ORIGIN` | `https://tradepilot-api-preview.example.invalid`, origin only |
| `TRADEPILOT_API_VERCEL_BYPASS` | Sensitive. Automation bypass value from the **backend** project. |

Keep both frontend variables server-side. The bypass travels to the backend in a request header, and the proxy does not forward a client-supplied bypass header or unrelated Vercel cookies.

## 3. Verify before production

- As an authorized Preview visitor, load the frontend URL at `/api/v1/health/ready`. Expect HTTP 200 and both `postgres` and `login_limiter` ready. Visit `/dashboard` without a TradePilot cookie and confirm it redirects to `/login`. The backend preview should itself require Vercel protection for a visitor without access.
- Sign in with the existing approved account. In the browser, verify `__Host-tradepilot_session` is `Secure`, `HttpOnly`, `SameSite=Strict`, path `/`, and host-only on the frontend. Reload the dashboard and check `/api/v1/auth/session`. Verify a bad Origin or missing CSRF header is rejected. Sign out, confirm the cookie is cleared, and confirm a dashboard reload redirects again.
- Verify the database role cannot insert paper orders or fills, and that order, agent start and Telegram test routes return 403. Use the existing paper summary for read-only balance verification.
- Inspect the backend build report and test one cold invocation. The local ASGI test does not certify Vercel build output or Supabase connectivity. Production access requires successful protected preview verification and owner approval. For approved production setup, change the backend's exact frontend origin to `https://tradepilot-ai-theta.vercel.app`, use the approved backend production origin in the frontend, and retain a protected routing setup.

If the frontend shows “Workspace unavailable,” verify its readiness proxy first. Check the exact backend alias and bypass configuration, then inspect backend readiness. A backend login 403 with working readiness usually points to a rejected Origin or disabled cloud API. A dashboard failure with working browser API calls warrants checking that the frontend server render uses the same alias and protection settings.

## Phase 14A verification

The isolated verification ran the actual Vercel ASGI entrypoint behind a preview-protection simulation and the Next.js frontend over HTTPS. FastAPI used a restricted test login over PostgreSQL `verify-full` with a disposable CA. The test passed readiness, unauthenticated redirect, rejected foreign Origin, login, secure cookie flags, dashboard reload, session lookup, blocked order/agent/Telegram writes, CSRF rejection, logout and session revocation. The six existing browser feature flows passed, including local analyst streaming. The full backend suite passed 138 tests. Ruff, frontend typecheck and frontend lint passed.

Hosted Preview build, Vercel protection and Supabase connectivity remain unverified. The local test used neither a hosted deployment nor the live database.

## Git preview commands

Run from the repository root after approving the preview push:

```bash
git switch -c phase14a-vercel-preview
git add -- apps/api/.python-version apps/api/vercel_app.py apps/api/app/main.py \
  apps/api/tests/test_vercel_entrypoint.py apps/web/next.config.ts \
  'apps/web/src/app/(platform)/layout.tsx' 'apps/web/src/app/api/v1/[...path]/route.ts' \
  apps/web/src/lib/api-client.ts apps/web/src/lib/api-upstream.ts \
  apps/web/src/lib/server-api.ts apps/web/tests/auth-flow.test.mjs apps/web/tests/paper-flow.test.mjs \
  docs/VERCEL_BACKEND_DEPLOYMENT.md docs/SERVERLESS_DEPLOYMENT.md
git diff --cached --check
git commit -m "Prepare protected Vercel FastAPI backend deployment"
git push -u origin phase14a-vercel-preview
```

## Phase 14B · LightGBM startup failure

FastAPI imports the versioned router at startup. The ML API and analyst context import `app.ml.inference`. Previously, that module imported artifact restoration from `app.ml.training`, which imports LightGBM and the rest of the training stack. This could abort initialization before readiness or authentication routes became available. The line reported by Vercel identifies the import that failed. The supplied logs do not identify which native library or installation detail caused that import to fail.

The base Python package contains the Vercel API dependencies. Numerical and training dependencies are in the `ml` extra. Keep Vercel's Install Command override unset so the Python builder installs the base dependencies from `apps/api/pyproject.toml`. FastAPI defers native ML imports until model evaluation. The Vercel entrypoint disables live model evaluation and returns `model_runtime_unavailable` from the authenticated signal endpoint. Stored model, evaluation, and prediction metadata remain readable. Local Docker installs the ML extra. GitHub Actions installs `.[ml]` for research and the base package for manual storage. For a direct local Python environment, use `python -m pip install '.[ml]'` from `apps/api`, or `python -m pip install '.[ml,test]'` for the full suite.

The backend suite passed 140 tests. The new regression started a fresh Vercel entrypoint process with native ML packages unavailable, verified the configured TLS mode and restricted role, and then used disposable PostgreSQL for readiness, login, session, and logout. The disposable connection does not certify hosted TLS. Ruff, the four CA preflight tests, and package metadata checks passed. Git confirmed the remote preview branch at `0cf54ba` before the fix. The failing deployment's Vercel Source metadata and hosted verification remain unavailable.

### Push the fix to the protected preview branch

```bash
git switch phase14a-vercel-preview
git add -- .github/workflows/scheduled-research.yml apps/api/Dockerfile \
  apps/api/pyproject.toml apps/api/vercel_app.py apps/api/app/main.py \
  apps/api/app/ml/inference.py apps/api/app/api/v1/ml.py \
  apps/api/app/analyst/context.py apps/api/tests/test_vercel_entrypoint.py \
  docs/VERCEL_BACKEND_DEPLOYMENT.md
git diff --cached --check
git commit -m "Isolate native ML dependencies from the Vercel API"
git push -u origin phase14a-vercel-preview
git rev-parse HEAD
```

In the **backend** Vercel project, open **Deployments** and select the new **Preview** deployment. In its **Source** details verify branch `phase14a-vercel-preview` and the SHA from `git rev-parse HEAD`. Confirm the root is `apps/api`, the preset is FastAPI, and the production branch is distinct from the preview branch. If you need to redeploy, use the deployment for the new SHA and deselect **Use existing Build Cache**. A redeploy of the failed older SHA would reuse the old source. [Vercel Git deployment behavior](https://vercel.com/docs/git)

Keep Production `TRADEPILOT_CLOUD_API_ENABLED=false`, and keep `CLOUD_SCHEDULE_ENABLED` and `CLOUD_TELEGRAM_ENABLED` false or unset. Use the previously configured restricted API role, session pooler and Supabase CA with `verify-full`. Verify health and readiness on the protected preview. Enable application auth only in that protected Preview environment to check login, session persistence and logout through the matching frontend preview. Verify live ML returns `model_runtime_unavailable` and paper orders are blocked. Keep the production frontend pointed at its existing origin until a separate approval.
