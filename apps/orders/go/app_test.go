// Unit tests of the HTTP contract against the in-memory store.
//
// Author: Animesh Kumar Dubey
package main

import (
	"context"
	"encoding/json"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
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
		`{"item":"x","quantity":5000}`, `not json`, `{"item":"x","quantity":1,"price":3}`} {
		if got := do(t, h, "POST", "/orders", body).Code; got != 400 {
			t.Errorf("POST %s = %d, want 400", body, got)
		}
	}
	if got := do(t, h, "GET", "/orders/abc", "").Code; got != 400 {
		t.Errorf("GET /orders/abc = %d, want 400", got)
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
