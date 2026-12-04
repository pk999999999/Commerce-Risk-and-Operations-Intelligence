# Production readiness and 10,000-user target

This repository is a working **local development** stack. A successful Compose CI run does not prove production security, availability, or capacity. The product target is **10,000 daily active users (DAU)**. Peak concurrent users, tenant count and skew, event rate, data volume, and latency objectives still need definition before sizing a deployment.

As a sizing hypothesis only, 20 API requests per active user per day would produce 200,000 requests/day, an average of about 2.3 requests/second. A 10x peak-to-average factor would imply about 23 requests/second. Neither assumption has been measured. The default 120 requests/minute **per tenant** limit is only 2 requests/second for a busy tenant. An operator can set a measured higher cap while retaining a 120 requests/minute per-credential limit and local edge limits. This is a control design, not proof of capacity.

[ADR-0002](ADR-0002-rate-limits.md) records the layered limits and the remaining production tests.

## Current evidence

- Two seeded tenants, multiple markets, event replay, tenant-scoped API/search/export checks, and an Airflow reconciliation DAG are exercised in CI.
- Sign-in attempts are limited per organization and email. API requests have Postgres-backed tenant and per-credential limits plus a local Nginx IP limit. These controls do not replace a distributed production gateway.
- CSV export streams batches instead of holding all orders in API memory.
- No 10,000-user benchmark, penetration test, restore drill, or public deployment has been completed.

## Release gates

| Gate | Required evidence | Current state |
|---|---|---|
| Workload definition | 10,000 DAU target plus observed requests per user, peak concurrency, orders and events per second, and tenant mix | Partial: DAU target only |
| Load | Repeatable tests at expected peak and at least 2x burst; report p50/p95/p99 API latency, throughput, errors, saturation, queue lag, and recovery | Open |
| Isolation | Automated cross-tenant API, search, analytics, export, background job, and database policy tests | Partial: API/search/export tests; database RLS absent |
| Authentication | MFA or managed identity, session revocation, password reset, credential-stuffing defenses, and security event monitoring | Partial: email-verified signup, optional Google sign-in, session revocation, password change, and sign-in throttling implemented; recovery and production abuse controls remain open |
| Infrastructure | TLS, private service networks, authenticated Kafka/Elasticsearch, least-privilege service identities, secrets manager, image scanning, and pinned image digests | Open |
| Data lifecycle | Retention and deletion across Postgres, Kafka, lake, ClickHouse, Elasticsearch, backups, and audit policy | Open |
| Reliability | Multi-node design, controlled migrations, backup/restore drill, alerting, incident runbooks, SLOs, and failure injection | Open |
| Independent security review | Threat model, dependency review, dynamic testing, and remediation of high/critical findings | Open |

## Capacity test sequence

1. Model 10,000 DAU with a representative tenant mix, requests per user, peak concurrency, and ingest rate. Use synthetic data with the same size and skew as the expected workload.
2. Deploy a non-production environment with the intended gateway, worker count, connection pool, database topology, and observability. Keep the local Compose stack as the functional reference only.
3. Run a warmup, a sustained peak, a 2x burst, a soak test, and a processor restart. Record host/container resource use, PostgreSQL connections and locks, Kafka lag, Spark batch duration, ClickHouse query latency, and Elasticsearch heap/queue behavior.
4. Verify tenant isolation and duplicate-free business outcomes under load, including replay after failure. Compare order/alert counts and hashes before and after recovery.
5. Publish hardware, versions, test data, commands, raw metrics, bottlenecks, and cost estimate. Claim 10,000-user support only for the measured workload and configuration.

For a first local API baseline, set `COMMERCE_BENCH_TOKEN` to a demo bearer token and run `python tools/bench_api.py --requests 100 --concurrency 10`. The probe reports status counts, throughput, and p50/p95/p99 latency without printing the token. It intentionally accepts only loopback HTTP targets. Its single-account traffic and default limits mean this probe cannot establish a 10,000-user claim; use a representative multi-account workload in an approved staging environment for that gate.

## Expected bottlenecks to resolve before a large deployment

The API opens PostgreSQL connections per request; authentication and usage accounting write to shared tenant rows. A high-traffic tenant can create lock contention. The single-broker Kafka and single-node Elasticsearch/ClickHouse/PostgreSQL services in Compose are development defaults. The Airflow SequentialExecutor and single API process are also development defaults. These require measured redesign and deployment-specific capacity planning, not a larger Compose host alone.

Daily reconciliation publishes ClickHouse groups and rebuilds Elasticsearch in bounded batches. The full Spark replay and source-lake scan still need volume and runtime measurements before assigning a production daily window.

## Security boundary

The local Compose file disables Elasticsearch security and uses plaintext Kafka. Never expose it to the internet. No software can be guaranteed impossible to hack or copy. A public repository exposes its source; preventing unauthorized copying requires a separate distribution and access decision. The release gate is to reduce risk through layered controls, testing, review, monitoring, and response.
