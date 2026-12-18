// Tests for the ECS health-check binary: exit 0 on 200 from /healthz/ready, exit 1 otherwise.
// Author: Animesh Kumar Dubey
package main

import (
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"testing"
)

// run calls main with PORT set and returns the exit code it asked for (0 when it returned).
func run(t *testing.T, port string) int {
	t.Helper()
	t.Setenv("PORT", port)
	code := 0
	exit = func(c int) { code = c }
	t.Cleanup(func() { exit = os.Exit })
	main()
	return code
}

func server(t *testing.T, status int) (string, *[]string) {
	t.Helper()
	var paths []string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		paths = append(paths, r.URL.Path)
		w.WriteHeader(status)
	}))
	t.Cleanup(srv.Close)
	u, _ := url.Parse(srv.URL)
	return u.Port(), &paths
}

func TestReadyAnswersExitZero(t *testing.T) {
	port, paths := server(t, http.StatusOK)
	if code := run(t, port); code != 0 {
		t.Fatalf("exit %d, want 0", code)
	}
	if len(*paths) != 1 || (*paths)[0] != "/healthz/ready" {
		t.Fatalf("probed %v, want [/healthz/ready]", *paths)
	}
}

func TestNotReadyExitsOne(t *testing.T) {
	port, _ := server(t, http.StatusServiceUnavailable)
	if code := run(t, port); code != 1 {
		t.Fatalf("exit %d, want 1", code)
	}
}

func TestNothingListeningExitsOne(t *testing.T) {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	_, port, _ := net.SplitHostPort(l.Addr().String())
	l.Close() // the port is free again: the connection is refused
	if code := run(t, port); code != 1 {
		t.Fatalf("exit %d, want 1", code)
	}
}

func TestDefaultPortIs8080(t *testing.T) {
	l, err := net.Listen("tcp", "127.0.0.1:8080")
	if err != nil {
		t.Skip("port 8080 is in use here:", err)
	}
	var got string
	srv := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { got = r.URL.Path })}
	go srv.Serve(l) //nolint:errcheck // closed below
	t.Cleanup(func() { srv.Close() })
	if code := run(t, ""); code != 0 || got != "/healthz/ready" {
		t.Fatalf("exit %d, path %q; want 0 and /healthz/ready on 8080", code, got)
	}
}
