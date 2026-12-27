// HTTP handlers, probes, metrics and the CPU-burn endpoint.
//
// Author: Animesh Kumar Dubey
package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"os"
	"sort"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

// App is the service: configuration, storage, state and counters.
type App struct {
	cfg      Config
	store    Store
	log      *slog.Logger
	started  atomic.Bool
	draining atomic.Bool
	inflight atomic.Int64
	served   atomic.Int64
	created  atomic.Int64

	mu       sync.Mutex
	requests map[string]int64 // "method|route|status" -> count
}

// NewApp wires the service together.
func NewApp(cfg Config, store Store, log *slog.Logger) *App {
	return &App{cfg: cfg, store: store, log: log, requests: map[string]int64{}}
}

// StartupDelay keeps readiness failing for STARTUP_DELAY_SECONDS, like a service warming a cache.
func (a *App) StartupDelay() {
	time.Sleep(a.cfg.StartupDelay)
	a.started.Store(true)
	a.log.Info("ready", "startupDelaySeconds", a.cfg.StartupDelay.Seconds())
}

// SetDraining makes readiness fail from now on (called on SIGTERM).
func (a *App) SetDraining() { a.draining.Store(true) }

// Inflight is the number of requests being served right now.
func (a *App) Inflight() int64 { return a.inflight.Load() }

// Served is the number of requests completed since start.
func (a *App) Served() int64 { return a.served.Load() }

// Routes returns the HTTP handler with every route of the contract.
func (a *App) Routes() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz/live", a.live)
	mux.HandleFunc("GET /healthz/ready", a.ready)
	mux.HandleFunc("GET /version", a.version)
	mux.HandleFunc("GET /orders", a.listOrders)
	mux.HandleFunc("POST /orders", a.createOrder)
	mux.HandleFunc("GET /orders/{id}", a.getOrder)
	mux.HandleFunc("GET /burn", a.burn)
	mux.HandleFunc("GET /metrics", a.metrics)
	return a.instrument(mux)
}

type statusWriter struct {
	http.ResponseWriter
	status int
}

func (w *statusWriter) WriteHeader(code int) {
	w.status = code
	w.ResponseWriter.WriteHeader(code)
}

// instrument counts requests per route and status, tracks in-flight requests and logs each call.
func (a *App) instrument(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		a.inflight.Add(1)
		start := time.Now()
		sw := &statusWriter{ResponseWriter: w, status: 200}
		defer func() {
			a.inflight.Add(-1)
			a.served.Add(1)
			route := routeOf(r.URL.Path)
			a.mu.Lock()
			a.requests[fmt.Sprintf("%s|%s|%d", r.Method, route, sw.status)]++
			a.mu.Unlock()
			if !strings.HasPrefix(route, "/healthz") && route != "/metrics" {
				a.log.Info("request", "method", r.Method, "path", r.URL.Path, "status", sw.status,
					"durationMs", time.Since(start).Milliseconds())
			}
		}()
		next.ServeHTTP(sw, r)
	})
}

// routeOf collapses ids so metrics have a bounded number of label values.
func routeOf(path string) string {
	if strings.HasPrefix(path, "/orders/") {
		return "/orders/{id}"
	}
	switch path {
	case "/healthz/live", "/healthz/ready", "/version", "/orders", "/burn", "/metrics":
		return path
	}
	return "other"
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func (a *App) live(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]string{"status": "UP"})
}

func (a *App) ready(w http.ResponseWriter, r *http.Request) {
	switch {
	case a.draining.Load():
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"status": "DRAINING"})
	case !a.started.Load():
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"status": "STARTING"})
	default:
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		if err := a.store.Ping(ctx); err != nil {
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"status": "DB_DOWN"})
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "UP"})
	}
}

func (a *App) version(w http.ResponseWriter, _ *http.Request) {
	host, _ := os.Hostname()
	writeJSON(w, http.StatusOK, map[string]string{
		"service": "orders", "language": "go", "version": a.cfg.Version,
		"greeting": a.cfg.Greeting, "hostname": host, "store": a.store.Kind(),
	})
}

func (a *App) listOrders(w http.ResponseWriter, r *http.Request) {
	orders, err := a.store.List(r.Context())
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": err.Error()})
		return
	}
	writeJSON(w, http.StatusOK, orders)
}

type createRequest struct {
	Item     string `json:"item"`
	Quantity int    `json:"quantity"`
}

func (a *App) createOrder(w http.ResponseWriter, r *http.Request) {
	var req createRequest
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<16))
	dec.DisallowUnknownFields()
	err := dec.Decode(&req)
	if err == nil && dec.Decode(&struct{}{}) != io.EOF {
		err = errors.New("more than one JSON value") // Decode stops after the first one
	}
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "body must be {\"item\": string, \"quantity\": int}"})
		return
	}
	req.Item = strings.TrimSpace(req.Item)
	if req.Item == "" || len(req.Item) > 100 || req.Quantity < 1 || req.Quantity > 1000 {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "item 1-100 chars, quantity 1-1000"})
		return
	}
	o, err := a.store.Create(r.Context(), req.Item, req.Quantity)
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": err.Error()})
		return
	}
	a.created.Add(1)
	w.Header().Set("Location", fmt.Sprintf("/orders/%d", o.ID))
	writeJSON(w, http.StatusCreated, o)
}

func (a *App) getOrder(w http.ResponseWriter, r *http.Request) {
	id, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "id must be a number"})
		return
	}
	o, err := a.store.Get(r.Context(), id)
	if errors.Is(err, ErrNotFound) {
		writeJSON(w, http.StatusNotFound, map[string]string{"error": "order not found"})
		return
	}
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": err.Error()})
		return
	}
	writeJSON(w, http.StatusOK, o)
}

// burn spins the CPU for ?ms= milliseconds (1-2000, default 100): load for the autoscaling lessons.
func (a *App) burn(w http.ResponseWriter, r *http.Request) {
	ms, err := strconv.Atoi(r.URL.Query().Get("ms"))
	if err != nil || ms < 1 {
		ms = 100
	}
	if ms > 2000 {
		ms = 2000
	}
	deadline := time.Now().Add(time.Duration(ms) * time.Millisecond)
	x := 0
	for time.Now().Before(deadline) {
		for i := 0; i < 10000; i++ {
			x ^= i * 31
		}
	}
	writeJSON(w, http.StatusOK, map[string]int{"burnedMs": ms, "checksum": x & 1})
}

// metrics writes the Prometheus text format by hand: no client library, so the format is visible.
func (a *App) metrics(w http.ResponseWriter, _ *http.Request) {
	w.Header().Set("Content-Type", "text/plain; version=0.0.4")
	a.mu.Lock()
	keys := make([]string, 0, len(a.requests))
	for k := range a.requests {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	fmt.Fprintln(w, "# HELP orders_http_requests_total HTTP requests by method, route and status.")
	fmt.Fprintln(w, "# TYPE orders_http_requests_total counter")
	for _, k := range keys {
		p := strings.SplitN(k, "|", 3)
		fmt.Fprintf(w, "orders_http_requests_total{method=%q,route=%q,status=%q} %d\n", p[0], p[1], p[2], a.requests[k])
	}
	a.mu.Unlock()
	fmt.Fprintln(w, "# HELP orders_created_total Orders created since start.")
	fmt.Fprintln(w, "# TYPE orders_created_total counter")
	fmt.Fprintf(w, "orders_created_total %d\n", a.created.Load())
	fmt.Fprintln(w, "# HELP orders_inflight_requests Requests being served now.")
	fmt.Fprintln(w, "# TYPE orders_inflight_requests gauge")
	fmt.Fprintf(w, "orders_inflight_requests %d\n", a.inflight.Load())
}
