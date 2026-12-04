# ADR-0002: Rate limits for a 10,000-DAU service

**Status:** Accepted for the local reference stack. Production values still require load evidence.

## Context

The local API originally allowed 120 authenticated requests per tenant per minute, enforced with one PostgreSQL row per tenant and minute. At the 10,000-DAU target, a busy tenant may exceed this cap even during legitimate use. Raising or removing the cap without replacement would widen the abuse and denial-of-service surface. The current limit also creates a hot database row.

The workload hypothesis in [production readiness](PRODUCTION_READINESS.md) is 20 API requests per daily active user, or about 200,000 requests/day at 10,000 DAU. Peak concurrency, tenant skew, and actual request rates remain unmeasured.

## Proposed decision

1. Keep a tenant-wide limit. Make its numeric value an operator-managed per-tenant setting with a conservative default; never silently disable it.
2. Add a separate per-user or per-API-key limit so one credential cannot consume the whole tenant allocation. Give sign-in its own stricter identity limit, already present in the local stack.
3. Apply coarse unauthenticated, IP/network, and global limits at a trusted edge gateway. Do not trust arbitrary `X-Forwarded-For` headers from clients.
4. Use an atomic shared limiter suitable for multiple API instances. For the local stack, PostgreSQL can remain the reference implementation. Before production, benchmark its row contention against a dedicated shared limiter and choose based on measured results.
5. Return `429` with `Retry-After`; emit metrics for allowed, rejected, and failed limiter operations. If the shared limiter fails, reject sensitive mutation and login requests instead of silently allowing unlimited traffic.
6. Keep a separate daily tenant usage quota for billing and abuse accounting. Do not treat a daily quota as a burst limiter.

## Verification before rollout

- Load test the target 10,000-DAU request mix with the busiest expected tenant and a 2x burst.
- Test concurrent requests from one principal and many principals; assert that limits are atomic across at least two API instances.
- Test unknown and revoked credentials, malformed forwarded headers, limiter outage, clock boundaries, and quota resets.
- Measure p95/p99 latency, rejected legitimate requests, PostgreSQL lock wait, and limiter memory/CPU.
- Roll out with a conservative plan limit, monitoring, and a rollback setting. Record the selected values and workload evidence in the load-test report.

## Current implementation

The default 120 requests/minute tenant cap remains active. An operator can set a measured cap up to 10,000/minute in `tenant_rate_policies`; the tenant admin API cannot change it. The application adds a 120 requests/minute per-user/API-key cap, and the local Nginx edge has coarse IP limits. The Nginx edge is a development reference, not a distributed production gateway or TLS termination. No 10,000-DAU claim has been demonstrated.
