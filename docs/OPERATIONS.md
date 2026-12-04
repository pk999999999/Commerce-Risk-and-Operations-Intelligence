# Operating the local system

## Start and verify

1. Install Docker Engine and Compose v2, then copy `.env.example` to `.env`. Replace all example secrets. `TOKEN_SECRET` must be at least 32 characters.
2. Run `docker compose config` to validate interpolation, then `docker compose up --build`.
3. Wait for `api`, `postgres`, `kafka`, `clickhouse`, and `elasticsearch` health checks. The one-shot `generator` should exit 0 after publishing a small demo batch. Open `http://127.0.0.1:8000`.
4. Sign in to `north-shop` as `admin@north.test` or `harbor-store` as `admin@harbor.test` with `DEMO_ADMIN_PASSWORD`. Compare their alerts and orders.
5. Get Airflow's local standalone admin password with `docker compose exec airflow cat /opt/airflow/standalone_admin_password.txt`, then open `http://127.0.0.1:8080`. Trigger `daily_reconciliation` manually or wait for its daily schedule. Check `/api/analytics/daily` with a bearer token.
6. Run pure Python tests with `python -m unittest discover -s tests -v`. To run live tenant checks, set `COMMERCE_INTEGRATION_URL=http://127.0.0.1:8000` and `DEMO_ADMIN_PASSWORD` in the test shell, then run the same command.

The default generator is intentionally small. `docker compose run --rm generator` repeats its daily deterministic IDs and tests replay. `docker compose --profile loadtest run --rm load-generator` publishes 100,000 orders plus related events only when explicitly requested. Onboarding an additional organization uses `docker compose run --rm -it api python -m app.onboard new-tenant 'New Tenant' admin@example.test --market US`; the command prompts for its password.

For an existing PostgreSQL volume, apply `sql/migrations/0002_login_rate_windows.sql` before deploying the sign-in limit: `docker compose exec -T postgres psql -U commerce -d commerce < sql/migrations/0002_login_rate_windows.sql`. New volumes receive the table from `sql/postgres.sql`. Sign-in permits up to 10 attempts per organization and email per minute; rejected attempts count. Purge expired login windows periodically after retaining enough history for incident review, for example with `DELETE FROM login_rate_windows WHERE window_start < now() - interval '7 days'` in a scheduled maintenance job.

Apply `sql/migrations/0003_layered_rate_limits.sql` to existing volumes before deploying layered API limits. The default remains 120 requests per tenant per minute; each user or API key also has a 120-request-per-minute limit. A deployment operator can assign a higher tenant cap to a measured plan by inserting a row in `tenant_rate_policies` with `tenant_id`, `minute_limit`, and `actor`. Do not expose this table to tenant administrators. Values are constrained to 1–10,000 requests/minute; the actual safe value must come from load tests and gateway capacity. Purge old `principal_rate_windows` rows after the incident-review period.

Apply `sql/migrations/0004_auth_sessions.sql` to existing volumes before deploying session-bound tokens. Existing bearer tokens have no session ID and will require users to sign in again. `POST /auth/logout` revokes the current bearer session, while other sessions remain usable. Purge expired session records only after the incident-review retention period, for example `DELETE FROM auth_sessions WHERE expires_at < now() - interval '7 days'` in a scheduled job. API keys have their separate revoke endpoint.

Signed-in users can change their own password in the UI or with `POST /auth/change-password`. The endpoint checks the current password, rate-limits attempts, and revokes all of that user's sessions after a successful change. Password reset without the current password still requires a separate identity-recovery design and trusted email or identity provider.

## Self-service signup and Google sign-in

Apply `sql/migrations/0005_signup_google.sql` to an existing PostgreSQL volume before deploying this version. New volumes receive the schema from `sql/postgres.sql`. Password signup creates an inactive organization admin and sends a one-time 24-hour verification link. In local mode the link is returned in the signup response so the flow can be tested without an email provider. For any other environment, set `PUBLIC_BASE_URL` to the HTTPS origin and configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM`, `SMTP_USER`, and `SMTP_PASSWORD` in a secret store. Signup is unavailable until delivery is configured. Delivery failures roll back registration so it can be retried.

To enable Google sign-in, create a Google Identity Services web OAuth client and set `GOOGLE_CLIENT_ID` to its client ID. Register the deployed HTTPS origin under authorized JavaScript origins. The browser sends the Google credential to the server, which verifies its signature, audience, issuer, expiry, and verified email. Google accounts are keyed by Google's stable subject ID within an organization. Existing password users must sign in first and link a Google account with the same verified email; Google sign-in does not automatically attach to a password account. Google signup creates a new organization and admin. No Google client secret is needed for this ID-token flow.

The local reverse proxy limits all `/auth/` routes per source IP. The API also limits signup attempts per email, but a production gateway needs distributed IP/device abuse controls and monitoring before exposing signup publicly. Purge expired verification rows and old signup rate windows on a scheduled maintenance task after the chosen audit retention period.

## Dependency and license notes

The build pulls free, self-hosted images and Python packages but still needs internet for image and Maven package downloads. The Spark Kafka connector is fetched by `spark-submit --packages` on first startup. Cache or mirror dependencies for offline environments. Kafka, Spark, Airflow, and ClickHouse use Apache 2.0; PostgreSQL uses the PostgreSQL License; FastAPI uses MIT. Elasticsearch's official self-managed distribution includes free features under Elastic's published licensing terms. Review the exact pinned distribution before redistribution.

The Compose stack is a development deployment. Local Elasticsearch security is disabled, Kafka uses plaintext, database credentials are shared by service containers, and Airflow standalone is a convenience deployment. Bind ports to loopback only. Do not expose this stack to the public internet.

The local Nginx edge is the only host-facing route to the API. It applies coarse source-IP limits (120 sign-in requests/minute and 6,000 API requests/minute, with bursts) before forwarding traffic. It does not provide TLS, a distributed counter, or trusted proxy configuration for a public deployment. Do not copy this exact edge configuration into an internet-facing environment.

## Failure and recovery

| Symptom | Check | Recovery |
|---|---|---|
| No new alerts | `docker compose logs processor kafka-init generator` | Confirm topic creation and Spark checkpoint progress; restart processor after fixing the dependency. |
| Invalid records | Inspect Parquet under `lake/dead_letter` through a Spark session | Fix the producer contract, then republish corrected events with new event IDs. |
| Search misses an alert | Compare `/api/alerts` with `/api/alerts/search` | Trigger `daily_reconciliation` to rebuild the index from PostgreSQL. |
| Daily metrics stale | Inspect Airflow DAG run logs and ClickHouse health | Rerun `daily_reconciliation`; ReplacingMergeTree keys make publishing repeatable. |
| Kafka offset loss | Check broker volume and Spark checkpoints | Restore both from a matched backup, or replay from earliest while retaining PostgreSQL business keys. |

PostgreSQL is authoritative for orders, alerts, users, and audit. The raw Parquet lake is the replay source for reconciliation. A stream microbatch can finish PostgreSQL and fail before ClickHouse; rerunning the batch job repairs the derived store. The search index is rebuilt from PostgreSQL. Do not delete checkpoints to troubleshoot a live cluster without a replay plan.

Order CSV export requests write an `orders.export_requested` audit row with the authenticated actor. The audit records the request, not proof that a client finished downloading the streamed file.

## Backup and restore

For local development, use `docker compose exec -T postgres pg_dump -U commerce -Fc commerce > commerce.dump` from a shell with a secure destination. Back up the `lake`, `checkpoints`, Kafka, and ClickHouse volumes separately with a coordinated snapshot; PostgreSQL alone is insufficient for a complete recovery. Restore PostgreSQL with `pg_restore` into an empty database, restore matching lake and Kafka snapshots, then run reconciliation. Test restore in an isolated Compose project before using backups operationally. Avoid committing dumps or credentials.

## Monitoring and security work still required

Current health checks cover process readiness; structured Spark logs and audit rows provide basic diagnostics. Before production, add metrics and trace export, Kafka lag alerts, index reconciliation alerts, restore drills, TLS, Kafka ACLs, least-privilege database roles, RLS policies, Elasticsearch authentication, a secret manager, image and dependency scanning, container read-only filesystems where possible, and a multi-node deployment plan. The local Postgres-backed rate limits need measured production sizing and gateway protection.

Retention is represented in tenant configuration, but automated deletion across PostgreSQL, lake, Kafka, ClickHouse, and Elasticsearch is not implemented. A tenant deletion request must be handled as an operational project until a verifiable workflow exists. Never claim deletion has completed by removing only one store.

## Optional cloud and legacy integrations

The `LakePaths` interface currently accepts only local storage. A GCS implementation would add a Spark Hadoop GCS connector and bucket IAM. A BigQuery publisher would read reconciled facts and require an explicit `ENABLE_BIGQUERY` flag, service identity, dataset configuration, dry-run cost estimate, and approval before any billable resource is created. Dataproc submission would package the existing Spark jobs and use a preapproved cluster or a separately approved provisioning step. No cloud resources are created by this repository.

Storm is reserved for a measured need for a separate subsecond rules path; it must not mirror the Spark pipeline. Flume is reserved for a legacy application log source that cannot emit the event contract. Neither is needed for the working local path.
