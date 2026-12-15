# Commerce Risk and Operations Intelligence

Multi-tenant local development platform for suspicious orders, shipment delays, and sales/fulfillment analytics. The [architecture decision record](docs/ADR-0001-architecture.md) describes the data flow, tenancy model, and tradeoffs.

## Status

The local end-to-end stack, integration tests, and Airflow reconciliation passed in [GitHub Actions CI on 2026-12-05](https://github.com/pk999999999/Commerce-Risk-and-Operations-Intelligence/actions/runs/47438265670). The stack also ran on the development host on 2026-12-08: signup and sign-in, the browser views, API workflows, streaming demo data, and Airflow reconciliation were exercised locally. Load testing has not been run. The Compose configuration is for local development, not a production deployment.

## Local setup

For Vercel web/API deployment, see [the Vercel deployment guide](docs/VERCEL.md).

### Railway and Google sign-in

Deploy the repository root as a Railway web service alongside PostgreSQL. Configure the Dockerfile path as `Dockerfile.api`, pre-deploy command as `python -m app.init_db`, and health check as `/health` (also supplied in `railway.toml`). Generate a public HTTPS domain. Set `DATABASE_URL` to the PostgreSQL service reference, `APP_ENV=production`, `PUBLIC_BASE_URL` to the HTTPS origin and `TOKEN_SECRET` to a unique random secret of at least 32 characters. Mount a writable persistent volume at `/app/media` for product photos. The web container serves both `/shop` and the seller workspace. For full operations analytics and alert search, also provision the ClickHouse, Elasticsearch and streaming services described in Compose and configure their connection variables. Configure SMTP variables from `.env.example` for password registration.

Create a Google OAuth client of type **Web application**. Add the exact public HTTPS origin and your local development origin (for example `http://localhost:8000`) under **Authorized JavaScript origins**. Set the public client ID in `GOOGLE_CLIENT_ID` and redeploy. For local Compose, set it in `.env` and run `docker compose up -d --build api edge`. Open **Account** on `/shop` to continue with Google. Existing password customers sign in first and link the matching Google account under **Account**.

Requirements: Docker Engine with Compose v2, at least 4 CPU cores and 8–12 GiB free RAM. Copy `.env.example` to `.env` and change the secrets. Run `docker compose up --build`. Open `http://localhost:8000` through the local Nginx edge; the API container is not exposed on a host port. Seeded organizations are `north-shop` (US, IN) and `harbor-store` (GB, US). The demo account is `admin@north.test` and the password in `DEMO_ADMIN_PASSWORD`. The synthetic generator sends a small finite dataset by default.

Data volumes persist across restarts. `docker compose down` stops services; `docker compose down -v` removes all local database and broker data. Never use the demo credentials on a network-exposed deployment. See [operations](docs/OPERATIONS.md) for health checks, replay, onboarding, Airflow, backup, and restore.

### UI-only preview without Docker

Run `python tools/preview_ui.py --port 8000` and open `http://127.0.0.1:8000`. This serves the actual browser HTML, CSS, and JavaScript on loopback for visual review. It does not start PostgreSQL, Kafka, Spark, ClickHouse, Elasticsearch, or the API. Sign-in and business requests return a clear 503 response; use the Compose setup above for functional testing.

## Browser workspace

The responsive browser UI covers the available API features:

| Area | What users can do | Access |
|---|---|---|
| Account access | Sign up with email verification, sign in with a password or configured Google account, link Google, change password, sign out | All users |
| Overview | Review recent alerts, orders, and market activity | All users |
| Risk alerts | Search, filter, inspect evidence, and update investigation status | View: all users; update: admins and investigators |
| Orders | Review recent orders and export the organization’s order history to CSV | All users |
| Analytics | Review sales by market and daily reconciled metrics | All users |
| Team | Add members and change roles or access | Admins |
| API keys | Create scoped keys, view metadata, and revoke keys; the secret appears once | Admins |
| Rules & limits | Update organization thresholds, event quota, and per-market rules; inspect version history | Admins |
| Audit trail | Review recent organization actions | Admins |

Google sign-in and production email delivery require external credentials. See [operations](docs/OPERATIONS.md) for configuration and migration steps. The browser UI stores its bearer session in memory, so a page reload requires signing in again.

## Planned operating commands

`docker compose logs -f processor` follows streaming work. `docker compose run --rm generator` emits another deterministic demo run. `docker compose --profile loadtest run --rm load-generator` is the explicit larger-volume path. Airflow is intended at `http://localhost:8080`; run the `daily_reconciliation` DAG after events land.

## Implemented versus planned

| Capability | State |
|---|---|
| Versioned event contract, two-tenant generator, duplicates, late and out-of-order events | Implemented; unit tested |
| Kafka, Spark stream, raw/dead-letter/curated Parquet | Implemented; Compose integration run passed in CI |
| PostgreSQL control plane, deterministic rules and alerts, API auth and tenant-scoped queries | Implemented; tenant isolation integration tests passed in CI |
| ClickHouse order facts, Elasticsearch search, investigator UI | Implemented; Compose integration run and search boundary test passed in CI |
| Airflow daily Spark replay and ClickHouse daily metrics | Implemented; reconciliation DAG test passed in CI |
| Tenant onboarding CLI, roles, API keys, quotas, audit, configuration history | Implemented; selected API key tests passed in CI |
| Production TLS, least-privilege roles, RLS, full deletion, observability, cloud adapters, Storm, Flume | Planned |

The [load-test report](docs/LOAD_TEST.md) records the unmeasured status and a reproducible measurement plan. No scale target is claimed. CI runs unit checks, a Python dependency audit, and a Compose smoke test on pushes and pull requests.

The [production-readiness plan](docs/PRODUCTION_READINESS.md) lists the security and capacity evidence required before a 10,000-user claim or internet-facing deployment.

## Software licenses

Kafka, Spark, Airflow: Apache 2.0. PostgreSQL: PostgreSQL License. ClickHouse: Apache 2.0. Elasticsearch: Elastic License 2.0 / SSPL / AGPL options vary by version and distribution; this local build uses the official self-managed distribution's free features. FastAPI: MIT. Check actual image and package license terms before redistribution.
