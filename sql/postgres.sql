CREATE TABLE IF NOT EXISTS tenants (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  retention_days INTEGER NOT NULL DEFAULT 90 CHECK (retention_days BETWEEN 1 AND 3650),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS markets (
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  code TEXT NOT NULL,
  PRIMARY KEY (tenant_id, code)
);
CREATE TABLE IF NOT EXISTS users (
  id BIGSERIAL PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  email TEXT NOT NULL,
  password_hash TEXT,
  google_sub TEXT,
  email_verified_at TIMESTAMPTZ,
  role TEXT NOT NULL CHECK (role IN ('admin','investigator','viewer')),
  active BOOLEAN NOT NULL DEFAULT true,
  UNIQUE (tenant_id, email),
  UNIQUE (tenant_id, google_sub),
  CHECK (password_hash IS NOT NULL OR google_sub IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS signup_verifications (
  token_hash TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  user_id BIGINT NOT NULL REFERENCES users(id),
  expires_at TIMESTAMPTZ NOT NULL,
  used_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS users_tenant_email_lower_idx ON users (tenant_id, lower(email));
CREATE INDEX IF NOT EXISTS signup_verifications_expiry_idx ON signup_verifications (expires_at);
CREATE TABLE IF NOT EXISTS auth_sessions (
  id_hash TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  user_id BIGINT NOT NULL REFERENCES users(id),
  expires_at TIMESTAMPTZ NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  revoked_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS auth_sessions_user_idx ON auth_sessions (tenant_id, user_id, expires_at);
CREATE INDEX IF NOT EXISTS auth_sessions_expiry_idx ON auth_sessions (expires_at);
CREATE TABLE IF NOT EXISTS api_keys (
  id BIGSERIAL PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  label TEXT NOT NULL,
  key_hash TEXT NOT NULL UNIQUE,
  role TEXT NOT NULL CHECK (role IN ('admin','investigator','viewer')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  revoked_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS processed_events (
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  event_id UUID NOT NULL,
  event_type TEXT NOT NULL,
  payload_hash TEXT NOT NULL,
  occurred_at TIMESTAMPTZ NOT NULL,
  processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, event_id)
);
CREATE TABLE IF NOT EXISTS orders (
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  order_id TEXT NOT NULL,
  market TEXT,
  amount NUMERIC(18,2),
  currency TEXT,
  email TEXT,
  order_at TIMESTAMPTZ,
  payment_status TEXT,
  payment_at TIMESTAMPTZ,
  shipment_status TEXT,
  shipment_at TIMESTAMPTZ,
  eta_at TIMESTAMPTZ,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, order_id)
);
CREATE INDEX IF NOT EXISTS orders_tenant_time_idx ON orders (tenant_id, order_at DESC);
CREATE TABLE IF NOT EXISTS alerts (
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  alert_id TEXT NOT NULL,
  order_id TEXT NOT NULL,
  rule TEXT NOT NULL,
  severity TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','investigating','closed')),
  evidence JSONB NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, alert_id)
);
CREATE INDEX IF NOT EXISTS alerts_tenant_created_idx ON alerts (tenant_id, created_at DESC);
CREATE TABLE IF NOT EXISTS tenant_config (
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  version INTEGER NOT NULL,
  fraud_amount NUMERIC(18,2) NOT NULL CHECK (fraud_amount > 0),
  daily_event_quota INTEGER NOT NULL CHECK (daily_event_quota > 0),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  actor TEXT NOT NULL,
  PRIMARY KEY (tenant_id, version)
);
CREATE TABLE IF NOT EXISTS market_rules (
  tenant_id TEXT NOT NULL,
  market TEXT NOT NULL,
  version INTEGER NOT NULL,
  fraud_amount NUMERIC(18,2) NOT NULL CHECK (fraud_amount > 0),
  actor TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, market, version),
  FOREIGN KEY (tenant_id, market) REFERENCES markets(tenant_id, code)
);
CREATE TABLE IF NOT EXISTS audit_logs (
  id BIGSERIAL PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  subject TEXT NOT NULL,
  detail JSONB NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS usage_daily (
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  day DATE NOT NULL,
  event_count BIGINT NOT NULL DEFAULT 0,
  api_count BIGINT NOT NULL DEFAULT 0,
  PRIMARY KEY (tenant_id, day)
);
CREATE TABLE IF NOT EXISTS api_rate_windows (
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  window_start TIMESTAMPTZ NOT NULL,
  request_count INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (tenant_id, window_start)
);
CREATE TABLE IF NOT EXISTS tenant_rate_policies (
  tenant_id TEXT PRIMARY KEY REFERENCES tenants(id),
  minute_limit INTEGER NOT NULL CHECK (minute_limit BETWEEN 1 AND 10000),
  actor TEXT NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS principal_rate_windows (
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  principal_hash TEXT NOT NULL,
  window_start TIMESTAMPTZ NOT NULL,
  request_count INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (tenant_id, principal_hash, window_start)
);
CREATE INDEX IF NOT EXISTS principal_rate_windows_time_idx ON principal_rate_windows (window_start);
CREATE TABLE IF NOT EXISTS login_rate_windows (
  identity_hash TEXT NOT NULL,
  window_start TIMESTAMPTZ NOT NULL,
  attempt_count INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (identity_hash, window_start)
);
CREATE INDEX IF NOT EXISTS login_rate_windows_time_idx ON login_rate_windows (window_start);
