// Command orders is the sample service every lesson in this repository builds, ships and deploys.
//
// Author: Animesh Kumar Dubey
//
// It is small on purpose, but it behaves like a real service, because the
// lessons test real behaviour: it answers liveness and readiness probes
// separately, can be slow to start (STARTUP_DELAY_SECONDS), drains in-flight
// requests on SIGTERM before it exits, exposes Prometheus metrics, logs JSON
// lines, stores orders in memory or in PostgreSQL (DATABASE_URL), and has a
// CPU-burning endpoint for the autoscaling lessons. The HTTP contract is in
// ../contract.md and is identical in the Java and Python versions.
package main

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"
)

// exit is os.Exit; the tests replace it to see the exit code without ending the test binary.
var exit = os.Exit

func main() {
	cfg := ConfigFromEnv()
	logger := slog.New(slog.NewJSONHandler(os.Stdout, nil)).With("service", "orders", "version", cfg.Version)

	store, err := NewStore(context.Background(), cfg.DatabaseURL)
	if err != nil {
		logger.Error("store init failed", "error", err.Error())
		exit(1)
		return
	}
	defer store.Close()

	app := NewApp(cfg, store, logger)
	srv := &http.Server{
		Addr:              ":" + strconv.Itoa(cfg.Port),
		Handler:           app.Routes(),
		ReadHeaderTimeout: 5 * time.Second,
	}

	go app.StartupDelay()

	errCh := make(chan error, 1)
	go func() {
		logger.Info("listening", "port", cfg.Port, "store", store.Kind())
		errCh <- srv.ListenAndServe()
	}()

	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGTERM, syscall.SIGINT)

	select {
	case err := <-errCh:
		if !errors.Is(err, http.ErrServerClosed) {
			logger.Error("server failed", "error", err.Error())
			exit(1)
			return
		}
	case sig := <-stop:
		// Graceful shutdown, in the order Kubernetes expects:
		// 1. fail readiness so the endpoint is removed from Services and load balancers;
		// 2. keep serving for DRAIN_DELAY_SECONDS while that removal propagates;
		// 3. stop accepting connections and wait for in-flight requests (up to the grace period).
		logger.Info("shutdown started", "signal", sig.String(), "inflight", app.Inflight())
		app.SetDraining()
		time.Sleep(cfg.DrainDelay)
		ctx, cancel := context.WithTimeout(context.Background(), cfg.ShutdownGrace)
		defer cancel()
		if err := srv.Shutdown(ctx); err != nil {
			logger.Error("shutdown timed out", "error", err.Error(), "inflight", app.Inflight())
			exit(1)
			return
		}
		logger.Info("shutdown complete", "served", app.Served())
	}
}
