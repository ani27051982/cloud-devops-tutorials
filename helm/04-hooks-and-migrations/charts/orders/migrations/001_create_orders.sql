-- 001: the orders table, exactly as the service creates it (CREATE TABLE IF NOT EXISTS keeps both in step).
-- Author: Animesh Kumar Dubey
CREATE TABLE IF NOT EXISTS orders (
    id BIGSERIAL PRIMARY KEY,
    item TEXT NOT NULL,
    quantity INT NOT NULL CHECK (quantity > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
