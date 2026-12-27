// Unit tests of the HTTP contract against the in-memory store.
//
// Author: Animesh Kumar Dubey
package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func newTestApp(t *testing.T, started bool) *App {
	t.Helper()
	store, err := NewStore(context.Background(), "")
	if err != nil {
		t.Fatal(err)
	}
	a := NewApp(Config{Version: "test", Greeting: "hi"}, store, slog.New(slog.NewJSONHandler(io.Discard, nil)))
	a.started.Store(started)
	return a
}

func do(t *testing.T, h http.Handler, method, path, body string) *httptest.ResponseRecorder {
	t.Helper()
	req := httptest.NewRequest(method, path, strings.NewReader(body))
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	return rec
}

func TestReadinessFollowsStartupAndDraining(t *testing.T) {
	a := newTestApp(t, false)
	h := a.Routes()
	if got := do(t, h, "GET", "/healthz/ready", "").Code; got != 503 {
		t.Fatalf("ready before startup = %d, want 503", got)
	}
	if got := do(t, h, "GET", "/healthz/live", "").Code; got != 200 {
		t.Fatalf("live before startup = %d, want 200", got)
	}
	a.started.Store(true)
	if got := do(t, h, "GET", "/healthz/ready", "").Code; got != 200 {
		t.Fatalf("ready after startup = %d, want 200", got)
	}
	a.SetDraining()
	if got := do(t, h, "GET", "/healthz/ready", "").Code; got != 503 {
		t.Fatalf("ready while draining = %d, want 503", got)
	}
	if got := do(t, h, "GET", "/healthz/live", "").Code; got != 200 {
		t.Fatalf("live while draining = %d, want 200 (draining is not dead)", got)
	}
}

func TestCreateGetList(t *testing.T) {
	h := newTestApp(t, true).Routes()
	rec := do(t, h, "POST", "/orders", `{"item":"book","quantity":2}`)
	if rec.Code != 201 || rec.Header().Get("Location") != "/orders/1" {
		t.Fatalf("create = %d %q", rec.Code, rec.Header().Get("Location"))
	}
	var o Order
	if err := json.Unmarshal(rec.Body.Bytes(), &o); err != nil || o.ID != 1 || o.Item != "book" || o.Quantity != 2 {
		t.Fatalf("created order = %+v (%v)", o, err)
	}
	if got := do(t, h, "GET", "/orders/1", "").Code; got != 200 {
		t.Fatalf("get = %d", got)
	}
	if got := do(t, h, "GET", "/orders/99", "").Code; got != 404 {
		t.Fatalf("missing = %d, want 404", got)
	}
	var list []Order
	_ = json.Unmarshal(do(t, h, "GET", "/orders", "").Body.Bytes(), &list)
	if len(list) != 1 {
		t.Fatalf("list has %d orders", len(list))
	}
}

func TestValidation(t *testing.T) {
	h := newTestApp(t, true).Routes()
	for _, body := range []string{`{}`, `{"item":"","quantity":1}`, `{"item":"x","quantity":0}`,
		`{"item":"x","quantity":5000}`, `not json`, `{"item":"x","quantity":1,"price":3}`,
		`{"item":"x","quantity":1} {}`, `{"item":"x","quantity":1}]`} {
		if got := do(t, h, "POST", "/orders", body).Code; got != 400 {
			t.Errorf("POST %s = %d, want 400", body, got)
		}
	}
	if got := do(t, h, "GET", "/orders/abc", "").Code; got != 400 {
		t.Errorf("GET /orders/abc = %d, want 400", got)
	}
}

// JSON can spell half a surrogate pair; it cannot be written as UTF-8, so it is stored as U+FFFD.
func TestHalfASurrogatePair(t *testing.T) {
	h := newTestApp(t, true).Routes()
	var o Order
	rec := do(t, h, "POST", "/orders", `{"item":"gift \ud83d","quantity":1}`)
	if err := json.Unmarshal(rec.Body.Bytes(), &o); err != nil || rec.Code != 201 || o.Item != "gift \ufffd" {
		t.Fatalf("create = %d %s (%v)", rec.Code, rec.Body.String(), err)
	}
	if got := do(t, h, "GET", "/orders", "").Code; got != 200 {
		t.Fatalf("list = %d", got)
	}
}

func TestVersionAndMetrics(t *testing.T) {
	h := newTestApp(t, true).Routes()
	var v map[string]string
	_ = json.Unmarshal(do(t, h, "GET", "/version", "").Body.Bytes(), &v)
	if v["version"] != "test" || v["greeting"] != "hi" || v["language"] != "go" || v["store"] != "memory" {
		t.Fatalf("version = %v", v)
	}
	do(t, h, "POST", "/orders", `{"item":"pen","quantity":1}`)
	do(t, h, "GET", "/orders/7", "")
	body := do(t, h, "GET", "/metrics", "").Body.String()
	for _, want := range []string{
		`orders_http_requests_total{method="POST",route="/orders",status="201"} 1`,
		`orders_http_requests_total{method="GET",route="/orders/{id}",status="404"} 1`,
		"orders_created_total 1",
		"# TYPE orders_inflight_requests gauge",
	} {
		if !strings.Contains(body, want) {
			t.Errorf("metrics missing %q\n%s", want, body)
		}
	}
}

func TestBurnClampsDuration(t *testing.T) {
	h := newTestApp(t, true).Routes()
	var out map[string]int
	_ = json.Unmarshal(do(t, h, "GET", "/burn?ms=5", "").Body.Bytes(), &out)
	if out["burnedMs"] != 5 {
		t.Fatalf("burn = %v", out)
	}
	_ = json.Unmarshal(do(t, h, "GET", "/burn?ms=-3", "").Body.Bytes(), &out)
	if out["burnedMs"] != 100 {
		t.Fatalf("default burn = %v", out)
	}
}

func TestConfigDefaults(t *testing.T) {
	t.Setenv("PORT", "")
	t.Setenv("SHUTDOWN_GRACE_SECONDS", "bad")
	c := ConfigFromEnv()
	if c.Port != 8080 || c.ShutdownGrace.Seconds() != 10 || c.Version != "dev" {
		t.Fatalf("defaults = %+v", c)
	}
	t.Setenv("STARTUP_DELAY_SECONDS", "1.5")
	if got := ConfigFromEnv().StartupDelay.Seconds(); got != 1.5 {
		t.Fatalf("startup delay = %v", got)
	}
}

// brokenStore fails every call, like a database that went away.
type brokenStore struct{}

var errDown = errors.New("database is down")

func (brokenStore) Create(context.Context, string, int) (Order, error) { return Order{}, errDown }
func (brokenStore) Get(context.Context, int64) (Order, error)          { return Order{}, errDown }
func (brokenStore) List(context.Context) ([]Order, error)              { return nil, errDown }
func (brokenStore) Ping(context.Context) error                         { return errDown }
func (brokenStore) Kind() string                                       { return "postgres" }
func (brokenStore) Close()                                             {}

func TestAStoreThatIsDown(t *testing.T) {
	a := NewApp(Config{}, brokenStore{}, slog.New(slog.NewJSONHandler(io.Discard, nil)))
	a.started.Store(true)
	h := a.Routes()
	for _, c := range []struct{ method, path, body, want string }{
		{"GET", "/healthz/ready", "", `{"status":"DB_DOWN"}`},
		{"GET", "/orders", "", `{"error":"database is down"}`},
		{"POST", "/orders", `{"item":"x","quantity":1}`, `{"error":"database is down"}`},
		{"GET", "/orders/1", "", `{"error":"database is down"}`},
	} {
		rec := do(t, h, c.method, c.path, c.body)
		want := 500
		if c.path == "/healthz/ready" {
			want = 503
		}
		if rec.Code != want || strings.TrimSpace(rec.Body.String()) != c.want {
			t.Errorf("%s %s = %d %s, want %d %s", c.method, c.path, rec.Code, rec.Body.String(), want, c.want)
		}
	}
}

func TestStartupDelayAndCounters(t *testing.T) {
	store, _ := NewStore(context.Background(), "")
	a := NewApp(Config{StartupDelay: 30 * time.Millisecond}, store, slog.New(slog.NewJSONHandler(io.Discard, nil)))
	start := time.Now()
	a.StartupDelay()
	if !a.started.Load() || time.Since(start) < 30*time.Millisecond {
		t.Fatal("StartupDelay must wait, then mark the service started")
	}
	h := a.Routes()
	do(t, h, "GET", "/healthz/live", "")
	do(t, h, "GET", "/nope", "")
	if a.Served() != 2 || a.Inflight() != 0 {
		t.Fatalf("served %d, inflight %d", a.Served(), a.Inflight())
	}
	if routeOf("/nope") != "other" || routeOf("/orders/7") != "/orders/{id}" || routeOf("/burn") != "/burn" {
		t.Fatal("routeOf")
	}
}

func TestBurnHasAnUpperBound(t *testing.T) {
	a := newTestApp(t, true)
	start := time.Now()
	rec := do(t, a.Routes(), "GET", "/burn?ms=5000", "")
	if !strings.Contains(rec.Body.String(), `"burnedMs":2000`) || time.Since(start) < 2*time.Second {
		t.Fatalf("burn: %s", rec.Body.String())
	}
}

func TestConfigFromTheEnvironment(t *testing.T) {
	t.Setenv("PORT", "9090")
	t.Setenv("APP_VERSION", "1.2.3")
	t.Setenv("GREETING", "")
	t.Setenv("DRAIN_DELAY_SECONDS", "1.5")
	t.Setenv("SHUTDOWN_GRACE_SECONDS", "-2")
	t.Setenv("DATABASE_URL", "postgres://db/orders")
	c := ConfigFromEnv()
	if c.Port != 9090 || c.Version != "1.2.3" || c.Greeting != "hello" || c.DrainDelay != 1500*time.Millisecond ||
		c.ShutdownGrace != 10*time.Second || c.DatabaseURL != "postgres://db/orders" {
		t.Fatalf("%+v", c)
	}
}
