// Tests of main: it serves, drains on SIGTERM and exits 0; it exits 1 when the port is taken or the
// grace period cuts a request off. main runs in a goroutine and the test sends SIGTERM to this process.
//
// Author: Animesh Kumar Dubey
package main

import (
	"encoding/json"
	"io"
	"net"
	"net/http"
	"os"
	"os/signal"
	"slices"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"
)

func freePort(t *testing.T) string {
	t.Helper()
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	return strconv.Itoa(l.Addr().(*net.TCPAddr).Port)
}

func status(url string) int {
	resp, err := http.Get(url)
	if err != nil {
		return 0
	}
	defer resp.Body.Close()
	io.Copy(io.Discard, resp.Body)
	return resp.StatusCode
}

// runMain starts main with the environment given, its log going to a pipe; it returns a channel that
// yields the exit code main asked for (0 when it returned) and a function that returns the log lines.
func runMain(t *testing.T, env map[string]string) (<-chan int, func() []map[string]any) {
	t.Helper()
	for _, k := range []string{"PORT", "DATABASE_URL", "STARTUP_DELAY_SECONDS", "DRAIN_DELAY_SECONDS", "SHUTDOWN_GRACE_SECONDS", "APP_VERSION"} {
		t.Setenv(k, env[k])
	}
	// Keep SIGTERM from ending the test binary even before main has called signal.Notify.
	guard := make(chan os.Signal, 8)
	signal.Notify(guard, syscall.SIGTERM)
	t.Cleanup(func() { signal.Stop(guard) })

	r, w, err := os.Pipe()
	if err != nil {
		t.Fatal(err)
	}
	stdout := os.Stdout
	os.Stdout = w
	code := make(chan int, 1)
	asked := 0
	exit = func(c int) { asked = c }
	go func() {
		main()
		code <- asked
	}()
	var out strings.Builder
	copied := make(chan struct{})
	go func() {
		io.Copy(&out, r)
		close(copied)
	}()
	t.Cleanup(func() { exit = os.Exit })
	lines := func() []map[string]any {
		os.Stdout = stdout
		w.Close()
		<-copied
		var got []map[string]any
		for _, line := range strings.Split(strings.TrimSpace(out.String()), "\n") {
			var m map[string]any
			if json.Unmarshal([]byte(line), &m) == nil {
				got = append(got, m)
			}
		}
		return got
	}
	return code, lines
}

func waitFor(t *testing.T, what string, ok func() bool) {
	t.Helper()
	deadline := time.Now().Add(15 * time.Second)
	for !ok() {
		if time.Now().After(deadline) {
			t.Fatalf("timed out waiting for %s", what)
		}
		time.Sleep(20 * time.Millisecond)
	}
}

// sigterm sends SIGTERM until main returns (main may not be listening for it yet on the first try).
func sigterm(t *testing.T, code <-chan int) int {
	t.Helper()
	deadline := time.After(20 * time.Second)
	tick := time.NewTicker(200 * time.Millisecond)
	defer tick.Stop()
	syscall.Kill(os.Getpid(), syscall.SIGTERM)
	for {
		select {
		case c := <-code:
			return c
		case <-tick.C:
			syscall.Kill(os.Getpid(), syscall.SIGTERM)
		case <-deadline:
			t.Fatal("main did not return after SIGTERM")
		}
	}
}

func messages(lines []map[string]any) []string {
	var out []string
	for _, l := range lines {
		out = append(out, l["msg"].(string))
	}
	return out
}

func TestMainServesThenDrainsOnSIGTERM(t *testing.T) {
	port := freePort(t)
	base := "http://127.0.0.1:" + port
	code, lines := runMain(t, map[string]string{"PORT": port, "APP_VERSION": "9.9.9",
		"STARTUP_DELAY_SECONDS": "0.2", "DRAIN_DELAY_SECONDS": "0.5", "SHUTDOWN_GRACE_SECONDS": "5"})
	waitFor(t, "listening", func() bool { return status(base+"/healthz/live") == 200 })
	waitFor(t, "ready after the startup delay", func() bool { return status(base+"/healthz/ready") == 200 })
	during := make(chan [2]int, 1)
	go func() {
		time.Sleep(250 * time.Millisecond) // inside the 0.5 s drain delay
		during <- [2]int{status(base + "/healthz/ready"), status(base + "/healthz/live")}
	}()
	if c := sigterm(t, code); c != 0 {
		t.Fatalf("exit code %d, want 0", c)
	}
	if got := <-during; got != [2]int{503, 200} {
		t.Fatalf("while draining: ready %d, live %d; want 503, 200", got[0], got[1])
	}
	log := lines()
	msgs := messages(log)
	if msgs[0] != "listening" && msgs[0] != "ready" {
		t.Fatalf("log starts with %q", msgs[0])
	}
	if msgs[len(msgs)-1] != "shutdown complete" || log[0]["version"] != "9.9.9" || log[0]["service"] != "orders" {
		t.Fatalf("log: %v", log)
	}
}

func TestMainExitsOneWhenThePortIsTaken(t *testing.T) {
	l, err := net.Listen("tcp", ":0")
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	code, lines := runMain(t, map[string]string{"PORT": strconv.Itoa(l.Addr().(*net.TCPAddr).Port)})
	select {
	case c := <-code:
		if c != 1 {
			t.Fatalf("exit code %d, want 1", c)
		}
	case <-time.After(10 * time.Second):
		t.Fatal("main kept running on a taken port")
	}
	// "ready" comes from the startup goroutine, so it may be logged before or after the failure.
	if msgs := messages(lines()); !slices.Contains(msgs, "server failed") || slices.Contains(msgs, "shutdown complete") {
		t.Fatalf("log: %v", msgs)
	}
}

func TestMainExitsOneWhenTheGracePeriodCutsARequestOff(t *testing.T) {
	port := freePort(t)
	base := "http://127.0.0.1:" + port
	code, lines := runMain(t, map[string]string{"PORT": port, "SHUTDOWN_GRACE_SECONDS": "0.2"})
	waitFor(t, "ready", func() bool { return status(base+"/healthz/ready") == 200 })
	go status(base + "/burn?ms=2000")
	waitFor(t, "the burn to start", func() bool {
		body, _ := http.Get(base + "/metrics")
		if body == nil {
			return false
		}
		defer body.Body.Close()
		text, _ := io.ReadAll(body.Body)
		return strings.Contains(string(text), "orders_inflight_requests 2") // the burn and this request
	})
	if c := sigterm(t, code); c != 1 {
		t.Fatalf("exit code %d, want 1", c)
	}
	if msgs := messages(lines()); msgs[len(msgs)-1] != "shutdown timed out" {
		t.Fatalf("log: %v", msgs)
	}
}
