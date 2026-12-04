ALTER TABLE users ALTER COLUMN password_hash DROP NOT NULL;
ALTER TABLE users ADD COLUMN IF NOT EXISTS google_sub TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified_at TIMESTAMPTZ;
UPDATE users SET email_verified_at=now() WHERE active=true AND email_verified_at IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS users_tenant_google_sub_idx ON users (tenant_id, google_sub);
CREATE UNIQUE INDEX IF NOT EXISTS users_tenant_email_lower_idx ON users (tenant_id, lower(email));
ALTER TABLE users ADD CONSTRAINT users_auth_method_check CHECK (password_hash IS NOT NULL OR google_sub IS NOT NULL);
CREATE TABLE IF NOT EXISTS signup_verifications (
  token_hash TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  user_id BIGINT NOT NULL REFERENCES users(id),
  expires_at TIMESTAMPTZ NOT NULL,
  used_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS signup_verifications_expiry_idx ON signup_verifications (expires_at);
