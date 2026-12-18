// Tests of the order stores: the in-memory one, the PostgreSQL one's SQL plumbing through a small
// database/sql driver that stands in for PostgreSQL, and (when ORDERS_TEST_DATABASE_URL is set, as in
// CI) the PostgreSQL store against a real database.
//
// Author: Animesh Kumar Dubey
package main

import (
	"context"
	"database/sql"
	"database/sql/driver"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// fakePG understands the four statements pgStore sends, keeps the rows in memory, and can be told to fail.
type fakePG struct {
	mu      sync.Mutex
	rows    [][]driver.Value
	fail    error // every statement returns this error
	badScan bool  // SELECT returns a row whose id is not a number
	rowsErr error // the row iteration ends with this error
	queries []string
}

func (f *fakePG) Open(string) (driver.Conn, error) { return &fakeConn{f}, nil }

type fakeConn struct{ pg *fakePG }

func (c *fakeConn) Prepare(string) (driver.Stmt, error) {
	return nil, errors.New("prepare not supported")
}
func (c *fakeConn) Close() error              { return nil }
func (c *fakeConn) Begin() (driver.Tx, error) { return nil, errors.New("no transactions") }

func (c *fakeConn) ExecContext(_ context.Context, query string, _ []driver.NamedValue) (driver.Result, error) {
	f := c.pg
	f.mu.Lock()
	defer f.mu.Unlock()
	f.queries = append(f.queries, query)
	if f.fail != nil {
		return nil, f.fail
	}
	if !strings.HasPrefix(query, "CREATE TABLE IF NOT EXISTS orders") {
		return nil, errors.New("unexpected exec: " + query)
	}
	return driver.RowsAffected(0), nil
}

func (c *fakeConn) QueryContext(_ context.Context, query string, args []driver.NamedValue) (driver.Rows, error) {
	f := c.pg
	f.mu.Lock()
	defer f.mu.Unlock()
	f.queries = append(f.queries, query)
	if f.fail != nil {
		return nil, f.fail
	}
	out := &fakeRows{err: f.rowsErr}
	switch {
	case strings.HasPrefix(query, "INSERT INTO orders (item, quantity) VALUES ($1, $2) RETURNING"):
		row := []driver.Value{int64(len(f.rows) + 1), args[0].Value, args[1].Value, time.Date(2026, 1, 2, 3, 4, 5, 0, time.UTC)}
		f.rows = append(f.rows, row)
		out.rows = [][]driver.Value{row}
	case strings.HasSuffix(query, "FROM orders WHERE id = $1"):
		for _, r := range f.rows {
			if r[0] == args[0].Value {
				out.rows = [][]driver.Value{r}
			}
		}
	case strings.HasSuffix(query, "FROM orders ORDER BY id"):
		out.rows = append(out.rows, f.rows...)
	default:
		return nil, errors.New("unexpected query: " + query)
	}
	if f.badScan {
		for i := range out.rows {
			out.rows[i] = append([]driver.Value{"not-a-number"}, out.rows[i][1:]...)
		}
	}
	return out, nil
}

func (c *fakeConn) Ping(context.Context) error { return c.pg.fail }

type fakeRows struct {
	rows [][]driver.Value
	err  error
}

func (r *fakeRows) Columns() []string { return []string{"id", "item", "quantity", "created_at"} }
func (r *fakeRows) Close() error      { return nil }
func (r *fakeRows) Next(dest []driver.Value) error {
	if len(r.rows) == 0 {
		if r.err != nil {
			return r.err
		}
		return io.EOF
	}
	copy(dest, r.rows[0])
	r.rows = r.rows[1:]
	return nil
}

// fakeDrivers numbers the drivers: database/sql keeps every registered driver for the life of the process.
var fakeDrivers atomic.Int64

func newFakeStore(t *testing.T) (*pgStore, *fakePG) {
	t.Helper()
	fake := &fakePG{}
	name := fmt.Sprintf("fakepg-%d", fakeDrivers.Add(1))
	sql.Register(name, fake)
	db, err := sql.Open(name, "")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { db.Close() })
	return &pgStore{db: db}, fake
}

func TestMemoryStore(t *testing.T) {
	s, err := NewStore(context.Background(), "")
	if err != nil {
		t.Fatal(err)
	}
	defer s.Close()
	ctx := context.Background()
	if s.Kind() != "memory" || s.Ping(ctx) != nil {
		t.Fatalf("kind %q, ping %v", s.Kind(), s.Ping(ctx))
	}
	b, _ := s.Create(ctx, "b", 2)
	a, _ := s.Create(ctx, "a", 1)
	if b.ID != 1 || a.ID != 2 || a.CreatedAt.Location() != time.UTC {
		t.Fatalf("ids %d %d, zone %v", b.ID, a.ID, a.CreatedAt.Location())
	}
	list, _ := s.List(ctx)
	if len(list) != 2 || list[0].Item != "b" || list[1].Item != "a" {
		t.Fatalf("list %+v: want ordered by id", list)
	}
	if _, err := s.Get(ctx, 9); !errors.Is(err, ErrNotFound) {
		t.Fatalf("get 9: %v", err)
	}
}

func TestPostgresStorePlumbing(t *testing.T) {
	s, fake := newFakeStore(t)
	ctx := context.Background()
	if err := s.migrate(ctx); err != nil {
		t.Fatal(err)
	}
	if s.Kind() != "postgres" || s.Ping(ctx) != nil {
		t.Fatalf("kind %q", s.Kind())
	}
	o, err := s.Create(ctx, "book", 3)
	if err != nil || o.ID != 1 || o.Item != "book" || o.Quantity != 3 || o.CreatedAt.Year() != 2026 {
		t.Fatalf("create: %+v, %v", o, err)
	}
	got, err := s.Get(ctx, 1)
	if err != nil || got != o {
		t.Fatalf("get: %+v, %v", got, err)
	}
	if _, err := s.Get(ctx, 2); !errors.Is(err, ErrNotFound) {
		t.Fatalf("get missing: %v, want ErrNotFound", err)
	}
	s.Create(ctx, "pen", 1)
	list, err := s.List(ctx)
	if err != nil || len(list) != 2 || list[1].Item != "pen" {
		t.Fatalf("list: %+v, %v", list, err)
	}
	empty, _ := newFakeStore(t)
	if list, err := empty.List(ctx); err != nil || list == nil || len(list) != 0 {
		t.Fatalf("an empty table lists as [] (JSON), not null: %#v, %v", list, err)
	}
	if len(fake.queries) != 6 {
		t.Fatalf("queries: %q", fake.queries)
	}
	s.Close()
	if err := s.Ping(ctx); err == nil {
		t.Fatal("ping after Close must fail")
	}
}

func TestPostgresStoreErrors(t *testing.T) {
	ctx := context.Background()
	s, fake := newFakeStore(t)
	fake.fail = errors.New("connection refused")
	if err := s.migrate(ctx); err == nil {
		t.Fatal("migrate must fail")
	}
	if _, err := s.Create(ctx, "x", 1); err == nil {
		t.Fatal("create must fail")
	}
	if _, err := s.Get(ctx, 1); err == nil || errors.Is(err, ErrNotFound) {
		t.Fatalf("get: %v, want the database error", err)
	}
	if _, err := s.List(ctx); err == nil {
		t.Fatal("list must fail")
	}
	if s.Ping(ctx) == nil {
		t.Fatal("ping must fail")
	}

	s, fake = newFakeStore(t)
	s.Create(ctx, "x", 1)
	fake.badScan = true
	if _, err := s.List(ctx); err == nil {
		t.Fatal("list must report a row it cannot scan")
	}
	fake.badScan, fake.rowsErr = false, errors.New("connection reset")
	if _, err := s.List(ctx); err == nil || err.Error() != "connection reset" {
		t.Fatalf("list: %v, want the iteration error", err)
	}
}

// TestPostgresStoreOnARealDatabase runs where a PostgreSQL is available (the CI job has a service container).
func TestPostgresStoreOnARealDatabase(t *testing.T) {
	url := os.Getenv("ORDERS_TEST_DATABASE_URL")
	if url == "" {
		t.Skip("ORDERS_TEST_DATABASE_URL is not set")
	}
	ctx := context.Background()
	s, err := NewStore(ctx, url)
	if err != nil {
		t.Fatal(err)
	}
	defer s.Close()
	if s.Kind() != "postgres" || s.Ping(ctx) != nil {
		t.Fatalf("kind %q", s.Kind())
	}
	o, err := s.Create(ctx, "real-db", 4)
	if err != nil {
		t.Fatal(err)
	}
	got, err := s.Get(ctx, o.ID)
	if err != nil || got.Item != "real-db" || got.Quantity != 4 {
		t.Fatalf("get: %+v, %v", got, err)
	}
	if _, err := s.Get(ctx, -1); !errors.Is(err, ErrNotFound) {
		t.Fatalf("get missing: %v", err)
	}
	list, err := s.List(ctx)
	if err != nil || len(list) == 0 || list[len(list)-1].ID != o.ID {
		t.Fatalf("list: %v", err)
	}
	if _, err := s.Create(ctx, "bad", 0); err == nil {
		t.Fatal("the CHECK constraint rejects quantity 0")
	}
}
