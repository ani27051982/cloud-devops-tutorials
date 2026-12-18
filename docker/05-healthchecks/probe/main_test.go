// Tests for the HEALTHCHECK probe: one GET on 127.0.0.1:$PORT, the status and body printed, exit 0 only on 200.
// Author: Animesh Kumar Dubey
package main

import (
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"strings"
	"testing"
)

// run calls main with the arguments and PORT given; it returns the exit code main asked for
// (0 when it returned) and what it printed.
func run(t *testing.T, port string, args ...string) (int, string) {
	t.Helper()
	t.Setenv("PORT", port) // empty: main falls back to 8080
	oldArgs, oldStdout := os.Args, os.Stdout
	os.Args = append([]string{"probe"}, args...)
	r, w, err := os.Pipe()
	if err != nil {
		t.Fatal(err)
	}
	os.Stdout = w
	code := 0
	exit = func(c int) { code = c }
	defer func() {
		os.Args, os.Stdout, exit = oldArgs, oldStdout, os.Exit
	}()
	main()
	w.Close()
	out, _ := io.ReadAll(r)
	return code, string(out)
}

func server(t *testing.T, status int, body string) (string, *[]string) {
	t.Helper()
	var paths []string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		paths = append(paths, r.URL.Path)
		w.WriteHeader(status)
		io.WriteString(w, body)
	}))
	t.Cleanup(srv.Close)
	u, _ := url.Parse(srv.URL)
	return u.Port(), &paths
}

func TestReadyExitsZeroAndPrintsTheAnswer(t *testing.T) {
	port, paths := server(t, http.StatusOK, "{\"status\":\"ready\"}\n")
	code, out := run(t, port)
	if code != 0 || out != "200 {\"status\":\"ready\"}\n" {
		t.Fatalf("exit %d, printed %q", code, out)
	}
	if len(*paths) != 1 || (*paths)[0] != "/healthz/ready" {
		t.Fatalf("probed %v, want [/healthz/ready]", *paths)
	}
}

func TestThePathArgument(t *testing.T) {
	port, paths := server(t, http.StatusOK, "alive")
	if code, _ := run(t, port, "/healthz/live"); code != 0 || (*paths)[0] != "/healthz/live" {
		t.Fatalf("exit %d, probed %v", code, *paths)
	}
}

func TestNotReadyExitsOne(t *testing.T) {
	port, _ := server(t, http.StatusServiceUnavailable, "draining")
	code, out := run(t, port)
	if code != 1 || out != "503 draining\n" {
		t.Fatalf("exit %d, printed %q", code, out)
	}
}

func TestOnlyTheFirst512BytesArePrinted(t *testing.T) {
	port, _ := server(t, http.StatusOK, strings.Repeat("x", 2000))
	_, out := run(t, port)
	if len(out) != len("200 ")+512+1 {
		t.Fatalf("printed %d bytes", len(out))
	}
}

func TestNothingListeningExitsOne(t *testing.T) {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	_, port, _ := net.SplitHostPort(l.Addr().String())
	l.Close() // the port is free again: the connection is refused
	code, out := run(t, port)
	if code != 1 || !strings.HasPrefix(out, "probe: ") || !strings.Contains(out, "refused") {
		t.Fatalf("exit %d, printed %q", code, out)
	}
}

func TestDefaultPortIs8080(t *testing.T) {
	l, err := net.Listen("tcp", "127.0.0.1:8080")
	if err != nil {
		t.Skip("port 8080 is busy on this machine")
	}
	srv := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		io.WriteString(w, "ready")
	})}
	go srv.Serve(l)
	t.Cleanup(func() { srv.Close() })
	if code, out := run(t, ""); code != 0 || out != "200 ready\n" {
		t.Fatalf("exit %d, printed %q", code, out)
	}
}
