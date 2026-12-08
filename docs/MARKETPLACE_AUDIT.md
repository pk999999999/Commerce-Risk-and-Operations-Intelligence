# Marketplace implementation audit

## Baseline and architecture

The same-origin Nginx gateway serves FastAPI REST endpoints and two browser applications written in HTML, CSS and JavaScript. PostgreSQL owns identity, tenant policy, operational orders and marketplace transactions. Kafka carries commerce events into Spark. ClickHouse serves analytics, Elasticsearch serves alert searches, and Airflow rebuilds derived data from Parquet. Compose runs the stack locally. Replacing FastAPI or adding a second ORM would split existing session and order logic without solving a current product requirement.

## Implemented and incomplete

The operations app has tenant-scoped password and Google authentication, email verification, team roles, alerts, search, CSV exports and daily analytics. The marketplace increment adds separate buyer sessions, a public catalog, seller listings with one image, guest bag, wishlist, addresses, COD checkout, seller-specific items, cancellations, returns and delivered-item reviews. A platform grant is distinct from a workspace admin role. Seller application decisions are audited. Platform grants require operator provisioning.

The detailed brief still requires seller identity verification and protected document storage, broader platform administration, shopper Google sign-in and recovery, variants, promotions, persistent authenticated carts, invoices, support, notifications, financial reconciliation, Razorpay, shipping integrations and deployment verification.

## Correctness and security findings

- The initial seller guard accepted workspace admins without platform approval. The approval gate now checks database state before seller operations and purchase. Existing tenants require enrollment.
- Simultaneous checkout retries could both pass the initial idempotency lookup. Checkout now serializes requests for a customer before checking the unique order key. Bind the key to a canonical request fingerprint and reject mismatched reuse in the next checkout revision.
- The original shopper email function produced a retailer verification URL for SMTP deliveries. It now generates a shopper link at the source.
- Marketplace orders enter the operational PostgreSQL table directly. A transactional outbox is needed to publish the same purchase and subsequent changes to Kafka for replay, alerts and analytics.
- Seller fulfillment needs parent-order locking and aggregate state per seller to handle concurrent split shipments and returns. COD delivery currently lacks collection reconciliation.
- Cart prices displayed from browser storage can become stale. Checkout uses authoritative database prices but needs a quote-confirmation step when totals change.
- Media uses local Docker storage and signature checks. Add decoded-image validation, size limits at the proxy, and external object storage before cloud deployment. Protect seller documents separately.
- Production identity controls still need password recovery, stronger password-hash migration, platform admin MFA, session cleanup and independently reviewed cross-role coverage.

## Database and delivery plan

PostgreSQL foreign keys link buyers, addresses, listings, wishlists, reviews and order items. Each order stores immutable prices and a delivery snapshot. Row locks protect inventory and a unique buyer/request key guards retries. Marketplace DDL currently runs during startup. Introduce versioned migrations with a separate migration identity before production rollout.

1. Complete the three account flows, business verification, approval screens and authorization regression tests.
2. Add normalized categories, brands, variants, image galleries, indexed catalog search and stock movement history.
3. Implement saved carts, authenticated cart merge, server quotes, shipping charges and transactional coupon redemption.
4. Complete the order lifecycle and outbox. Integrate Razorpay test orders, signed webhooks, reconciliation, refunds and invoices.
5. Build seller finance and platform moderation, promotions, support, notifications and role-specific reporting.
6. Exercise concurrent purchases, split fulfillment, suspended sellers, checkout retries and payment failures in CI. Run browser and load tests against realistic traffic.
7. Deploy the static storefront through Vercel and the persistent services through Railway or equivalent managed services. Verify object storage, SMTP, payment webhooks, backup restoration, monitoring and capacity in staging.
