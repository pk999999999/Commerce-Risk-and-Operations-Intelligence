# Production readiness and 10,000-user target

This repository is a working **local development** stack. A successful Compose CI run does not prove production security, availability, or 10,000-user capacity. The target must specify registered accounts, daily active users, peak concurrent users, tenant count, event rate, data volume, and latency objectives before sizing a deployment.

## Current evidence

- Two seeded tenants, multiple markets, event replay, tenant-scoped API/search/export checks, and an Airflow reconciliation DAG are exercised in CI.
- Sign-in attempts are limited per organization and email. API requests have a local Postgres-backed tenant limit. These controls do not replace edge-wide abuse protection.
- CSV export streams batches instead of holding all orders in API memory.
- No 10,000-user benchmark, penetration test, restore drill, or public deployment has been completed.

## Release gates

| Gate | Required evidence | Current state |
|---|---|---|
| Workload definition | Registered, daily active, and concurrent users; requests per second; orders and events per second; number and size of tenants | Open |
| Load | Repeatable tests at expected peak and at least 2x burst; report p50/p95/p99 API latency, throughput, errors, saturation, queue lag, and recovery | Open |
| Isolation | Automated cross-tenant API, search, analytics, export, background job, and database policy tests | Partial: API/search/export tests; database RLS absent |
| Authentication | MFA or managed identity, session revocation, password reset, credential-stuffing defenses, and security event monitoring | Open |
| Infrastructure | TLS, private service networks, authenticated Kafka/Elasticsearch, least-privilege service identities, secrets manager, image scanning, and pinned image digests | Open |
| Data lifecycle | Retention and deletion across Postgres, Kafka, lake, ClickHouse, Elasticsearch, backups, and audit policy | Open |
| Reliability | Multi-node design, controlled migrations, backup/restore drill, alerting, incident runbooks, SLOs, and failure injection | Open |
| Independent security review | Threat model, dependency review, dynamic testing, and remediation of high/critical findings | Open |

## Capacity test sequence

1. Define a representative tenant mix, account count, active-user ratio, peak concurrency, and ingest rate. Use synthetic data with the same size and skew as the expected workload.
2. Deploy a non-production environment with the intended gateway, worker count, connection pool, database topology, and observability. Keep the local Compose stack as the functional reference only.
3. Run a warmup, a sustained peak, a 2x burst, a soak test, and a processor restart. Record host/container resource use, PostgreSQL connections and locks, Kafka lag, Spark batch duration, ClickHouse query latency, and Elasticsearch heap/queue behavior.
4. Verify tenant isolation and duplicate-free business outcomes under load, including replay after failure. Compare order/alert counts and hashes before and after recovery.
5. Publish hardware, versions, test data, commands, raw metrics, bottlenecks, and cost estimate. Claim 10,000-user support only for the measured workload and configuration.

## Expected bottlenecks to resolve before a large deployment

The API opens PostgreSQL connections per request; authentication and usage accounting write to shared tenant rows. A high-traffic tenant can create lock contention. The single-broker Kafka and single-node Elasticsearch/ClickHouse/PostgreSQL services in Compose are development defaults. The Airflow SequentialExecutor and single API process are also development defaults. These require measured redesign and deployment-specific capacity planning, not a larger Compose host alone.

## Security boundary

The local Compose file disables Elasticsearch security and uses plaintext Kafka. Never expose it to the internet. No software can be guaranteed impossible to hack or copy. A public repository exposes its source; preventing unauthorized copying requires a separate distribution and access decision. The release gate is to reduce risk through layered controls, testing, review, monitoring, and response.
