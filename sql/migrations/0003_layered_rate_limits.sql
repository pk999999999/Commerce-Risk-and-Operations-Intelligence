-- Apply to existing PostgreSQL volumes before deploying layered API limits.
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
