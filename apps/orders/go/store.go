// Order storage: in memory by default, PostgreSQL when DATABASE_URL is set.
//
// Author: Animesh Kumar Dubey
package main

import (
	"context"
	"database/sql"
	"errors"
	"sort"
	"sync"
	"time"

	_ "github.com/jackc/pgx/v5/stdlib" // registers the "pgx" database/sql driver
)

// Order is one customer order.
type Order struct {
	ID        int64     `json:"id"`
	Item      string    `json:"item"`
	Quantity  int       `json:"quantity"`
	CreatedAt time.Time `json:"createdAt"`
}

// ErrNotFound is returned when an order id does not exist.
var ErrNotFound = errors.New("order not found")

// Store saves and reads orders.
type Store interface {
	Create(ctx context.Context, item string, quantity int) (Order, error)
	Get(ctx context.Context, id int64) (Order, error)
	List(ctx context.Context) ([]Order, error)
	Ping(ctx context.Context) error
	Kind() string
	Close()
}

// NewStore returns a PostgreSQL store for a non-empty URL, otherwise an in-memory one.
func NewStore(ctx context.Context, databaseURL string) (Store, error) {
	if databaseURL == "" {
		return &memStore{orders: map[int64]Order{}}, nil
	}
	db, err := sql.Open("pgx", databaseURL)
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(10)
	s := &pgStore{db: db}
	// The database may start after the service (Compose, a StatefulSet): retry for up to 60 s.
	deadline := time.Now().Add(60 * time.Second)
	for {
		if err = s.migrate(ctx); err == nil {
			return s, nil
		}
		if time.Now().After(deadline) {
			return nil, err
		}
		time.Sleep(time.Second)
	}
}

type memStore struct {
	mu     sync.Mutex
	next   int64
	orders map[int64]Order
}

func (m *memStore) Create(_ context.Context, item string, quantity int) (Order, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.next++
	o := Order{ID: m.next, Item: item, Quantity: quantity, CreatedAt: time.Now().UTC()}
	m.orders[o.ID] = o
	return o, nil
}

func (m *memStore) Get(_ context.Context, id int64) (Order, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	o, ok := m.orders[id]
	if !ok {
		return Order{}, ErrNotFound
	}
	return o, nil
}

func (m *memStore) List(_ context.Context) ([]Order, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := make([]Order, 0, len(m.orders))
	for _, o := range m.orders {
		out = append(out, o)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ID < out[j].ID })
	return out, nil
}

func (m *memStore) Ping(context.Context) error { return nil }
func (m *memStore) Kind() string               { return "memory" }
func (m *memStore) Close()                     {}

type pgStore struct{ db *sql.DB }

func (p *pgStore) migrate(ctx context.Context) error {
	_, err := p.db.ExecContext(ctx, `CREATE TABLE IF NOT EXISTS orders (
		id BIGSERIAL PRIMARY KEY,
		item TEXT NOT NULL,
		quantity INT NOT NULL CHECK (quantity > 0),
		created_at TIMESTAMPTZ NOT NULL DEFAULT now())`)
	return err
}

func (p *pgStore) Create(ctx context.Context, item string, quantity int) (Order, error) {
	var o Order
	err := p.db.QueryRowContext(ctx,
		`INSERT INTO orders (item, quantity) VALUES ($1, $2) RETURNING id, item, quantity, created_at`,
		item, quantity).Scan(&o.ID, &o.Item, &o.Quantity, &o.CreatedAt)
	return o, err
}

func (p *pgStore) Get(ctx context.Context, id int64) (Order, error) {
	var o Order
	err := p.db.QueryRowContext(ctx, `SELECT id, item, quantity, created_at FROM orders WHERE id = $1`, id).
		Scan(&o.ID, &o.Item, &o.Quantity, &o.CreatedAt)
	if errors.Is(err, sql.ErrNoRows) {
		return Order{}, ErrNotFound
	}
	return o, err
}

func (p *pgStore) List(ctx context.Context) ([]Order, error) {
	rows, err := p.db.QueryContext(ctx, `SELECT id, item, quantity, created_at FROM orders ORDER BY id`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Order{}
	for rows.Next() {
		var o Order
		if err := rows.Scan(&o.ID, &o.Item, &o.Quantity, &o.CreatedAt); err != nil {
			return nil, err
		}
		out = append(out, o)
	}
	return out, rows.Err()
}

func (p *pgStore) Ping(ctx context.Context) error { return p.db.PingContext(ctx) }
func (p *pgStore) Kind() string                   { return "postgres" }
func (p *pgStore) Close()                         { _ = p.db.Close() }
