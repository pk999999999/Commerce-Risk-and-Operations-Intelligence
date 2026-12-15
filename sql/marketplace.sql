-- Idempotent marketplace migration. Applied on API startup for existing local volumes.
CREATE TABLE IF NOT EXISTS shop_image_blobs (
  image_key UUID PRIMARY KEY,
  content_type TEXT NOT NULL,
  content BYTEA NOT NULL
);
CREATE TABLE IF NOT EXISTS shop_products (
  id UUID PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  title TEXT NOT NULL CHECK (length(title) BETWEEN 3 AND 180),
  description TEXT NOT NULL DEFAULT '',
  category TEXT NOT NULL,
  price NUMERIC(12,2) NOT NULL CHECK (price > 0),
  stock INTEGER NOT NULL CHECK (stock >= 0),
  image_key UUID,
  active BOOLEAN NOT NULL DEFAULT false,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS shop_products_public_idx ON shop_products (category, created_at DESC) WHERE active;
CREATE INDEX IF NOT EXISTS shop_products_seller_idx ON shop_products (tenant_id, created_at DESC);
CREATE TABLE IF NOT EXISTS shop_customers (
  id BIGSERIAL PRIMARY KEY,
  email TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  verified_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS shop_customers_email_lower_idx ON shop_customers (lower(email));
ALTER TABLE shop_customers ADD COLUMN IF NOT EXISTS google_sub TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS shop_customer_google_identity ON shop_customers (google_sub);
CREATE TABLE IF NOT EXISTS shop_verifications (
  token_hash TEXT PRIMARY KEY,
  customer_id BIGINT NOT NULL REFERENCES shop_customers(id),
  expires_at TIMESTAMPTZ NOT NULL,
  used_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS shop_sessions (
  id_hash TEXT PRIMARY KEY,
  customer_id BIGINT NOT NULL REFERENCES shop_customers(id),
  expires_at TIMESTAMPTZ NOT NULL,
  revoked_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS shop_addresses (
  id BIGSERIAL PRIMARY KEY,
  customer_id BIGINT NOT NULL REFERENCES shop_customers(id),
  recipient TEXT NOT NULL,
  phone TEXT NOT NULL,
  line1 TEXT NOT NULL,
  city TEXT NOT NULL,
  region TEXT NOT NULL,
  postal_code TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS shop_orders (
  id UUID PRIMARY KEY,
  customer_id BIGINT NOT NULL REFERENCES shop_customers(id),
  address_snapshot JSONB NOT NULL,
  total NUMERIC(12,2) NOT NULL CHECK (total > 0),
  payment_method TEXT NOT NULL CHECK (payment_method = 'cod'),
  status TEXT NOT NULL DEFAULT 'placed' CHECK (status IN ('placed','processing','shipped','delivered','cancelled')),
  idempotency_key UUID NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (customer_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS shop_orders_customer_idx ON shop_orders (customer_id, created_at DESC);
CREATE TABLE IF NOT EXISTS shop_order_items (
  id BIGSERIAL PRIMARY KEY,
  order_id UUID NOT NULL REFERENCES shop_orders(id),
  product_id UUID NOT NULL REFERENCES shop_products(id),
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  title_snapshot TEXT NOT NULL,
  unit_price NUMERIC(12,2) NOT NULL CHECK (unit_price > 0),
  quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 20),
  status TEXT NOT NULL DEFAULT 'placed' CHECK (status IN ('placed','processing','shipped','delivered','cancelled','return_requested','returned'))
);
CREATE INDEX IF NOT EXISTS shop_order_items_seller_idx ON shop_order_items (tenant_id, order_id);
CREATE TABLE IF NOT EXISTS shop_wishlist (
  customer_id BIGINT NOT NULL REFERENCES shop_customers(id),
  product_id UUID NOT NULL REFERENCES shop_products(id),
  PRIMARY KEY (customer_id, product_id)
);
CREATE TABLE IF NOT EXISTS shop_reviews (
  customer_id BIGINT NOT NULL REFERENCES shop_customers(id),
  product_id UUID NOT NULL REFERENCES shop_products(id),
  rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
  body TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (customer_id, product_id)
);
CREATE TABLE IF NOT EXISTS platform_admins (
  user_id bigint PRIMARY KEY REFERENCES users(id),
  granted_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS seller_applications (
  tenant_id text PRIMARY KEY REFERENCES tenants(id),
  business_name text NOT NULL,
  status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected','suspended')),
  updated_at timestamptz NOT NULL DEFAULT now()
);

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='shop_orders_state_v2' AND conrelid='shop_orders'::regclass) THEN
    ALTER TABLE shop_orders DROP CONSTRAINT IF EXISTS shop_orders_status_check;
    ALTER TABLE shop_orders ADD CONSTRAINT shop_orders_state_v2 CHECK
      (status IN ('placed','processing','shipped','delivered','cancelled','returned','return_requested','partially_fulfilled'));
  END IF;
END $$;
