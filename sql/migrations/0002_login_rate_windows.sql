-- Apply to existing PostgreSQL volumes before deploying the sign-in limit.
CREATE TABLE IF NOT EXISTS login_rate_windows (
  identity_hash TEXT NOT NULL,
  window_start TIMESTAMPTZ NOT NULL,
  attempt_count INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (identity_hash, window_start)
);
CREATE INDEX IF NOT EXISTS login_rate_windows_time_idx ON login_rate_windows (window_start);
