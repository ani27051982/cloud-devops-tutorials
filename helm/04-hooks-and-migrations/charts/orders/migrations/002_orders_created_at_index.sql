-- 002: an index for "latest orders" queries. Additive, so the running version is unaffected.
-- Author: Animesh Kumar Dubey
CREATE INDEX IF NOT EXISTS orders_created_at_idx ON orders (created_at);
