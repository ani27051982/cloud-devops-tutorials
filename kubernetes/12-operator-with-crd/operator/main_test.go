// Tests for the operator's command line: flags, a manager that starts and stops, and the ways it fails.
//
// Author: Animesh Kumar Dubey
//
// run gets its flags, cluster config and stop signal as arguments, so the
// manager is started here against a small stand-in API server (discovery and
// empty lists only) and stopped by cancelling its context; the integration test
// on kind runs the real image against a real cluster.
package main

import (
	"context"
	"encoding/json"
	"flag"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	"k8s.io/client-go/rest"
)

// apiServer answers discovery for the three kinds the operator watches, lists them empty,
// and holds watches open until the client goes away.
func apiServer(t *testing.T) *httptest.Server {
	t.Helper()
	resources := map[string][]map[string]any{
		"/api/v1": {{"name": "services", "singularName": "service", "namespaced": true, "kind": "Service",
			"verbs": []string{"get", "list", "watch", "create", "update", "patch", "delete"}}},
		"/apis/apps/v1": {{"name": "deployments", "singularName": "deployment", "namespaced": true, "kind": "Deployment",
			"verbs": []string{"get", "list", "watch", "create", "update", "patch", "delete"}}},
		"/apis/cdt.example.com/v1alpha1": {{"name": "orderservices", "singularName": "orderservice", "namespaced": true,
			"kind": "OrderService", "verbs": []string{"get", "list", "watch", "update", "patch"}},
			{"name": "orderservices/status", "namespaced": true, "kind": "OrderService", "verbs": []string{"get", "update", "patch"}}},
	}
	groups := map[string]string{"apps": "v1", "cdt.example.com": "v1alpha1"}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		reply := func(v any) { _ = json.NewEncoder(w).Encode(v) }
		switch p := r.URL.Path; {
		case p == "/api":
			reply(map[string]any{"kind": "APIVersions", "versions": []string{"v1"}})
		case p == "/apis":
			var list []map[string]any
			for g, v := range groups {
				gv := map[string]string{"groupVersion": g + "/" + v, "version": v}
				list = append(list, map[string]any{"name": g, "versions": []any{gv}, "preferredVersion": gv})
			}
			reply(map[string]any{"kind": "APIGroupList", "apiVersion": "v1", "groups": list})
		case resources[p] != nil:
			gv := strings.TrimPrefix(strings.TrimPrefix(p, "/apis/"), "/api/")
			reply(map[string]any{"kind": "APIResourceList", "apiVersion": "v1", "groupVersion": gv, "resources": resources[p]})
		case r.URL.Query().Get("watch") == "true":
			w.WriteHeader(http.StatusOK)
			w.(http.Flusher).Flush()
			<-r.Context().Done()
		default:
			lists := map[string][2]string{"services": {"v1", "ServiceList"}, "deployments": {"apps/v1", "DeploymentList"},
				"orderservices": {"cdt.example.com/v1alpha1", "OrderServiceList"}}
			list, ok := lists[p[strings.LastIndex(p, "/")+1:]]
			if !ok {
				http.NotFound(w, r)
				return
			}
			reply(map[string]any{"kind": list[1], "apiVersion": list[0], "metadata": map[string]string{"resourceVersion": "1"},
				"items": []any{}})
		}
	}))
	t.Cleanup(srv.Close)
	return srv
}

func freeAddr(t *testing.T) string {
	t.Helper()
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	return l.Addr().String()
}

func flags() *flag.FlagSet {
	fs := flag.NewFlagSet("orders-operator", flag.ContinueOnError)
	fs.SetOutput(io.Discard)
	return fs
}

func configFor(srv *httptest.Server) func() *rest.Config {
	return func() *rest.Config { return &rest.Config{Host: srv.URL} }
}

func get(url string) (int, string) {
	resp, err := http.Get(url)
	if err != nil {
		return 0, err.Error()
	}
	defer resp.Body.Close()
	b, _ := io.ReadAll(resp.Body)
	return resp.StatusCode, string(b)
}

// started is set once a manager has registered the controller in this test binary; a name can be
// registered only once per process, so with -count=2 the second run of the next test is skipped.
var started bool

func TestTheManagerServesProbesAndMetricsAndStopsWhenSignalled(t *testing.T) {
	if started {
		t.Skip("the orderservice controller can be registered once per process")
	}
	started = true
	srv := apiServer(t)
	probe, metrics := freeAddr(t), freeAddr(t)
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() {
		done <- run(flags(), []string{"--health-probe-bind-address=" + probe, "--metrics-bind-address=" + metrics,
			"--zap-log-level=error"}, configFor(srv), func() context.Context { return ctx })
	}()

	deadline := time.Now().Add(20 * time.Second)
	for {
		if code, _ := get("http://" + probe + "/readyz"); code == http.StatusOK {
			break
		}
		select {
		case err := <-done:
			t.Fatalf("run returned before /readyz answered: %v", err)
		default:
		}
		if time.Now().After(deadline) {
			cancel()
			t.Fatalf("/readyz never answered 200: %v", <-done)
		}
		time.Sleep(50 * time.Millisecond)
	}
	if code, _ := get("http://" + probe + "/healthz"); code != http.StatusOK {
		t.Errorf("/healthz = %d", code)
	}
	var body string
	for time.Now().Before(deadline) {
		var code int
		if code, body = get("http://" + metrics + "/metrics"); code == http.StatusOK &&
			strings.Contains(body, `controller="orderservice"`) {
			break
		}
		time.Sleep(50 * time.Millisecond)
	}
	if !strings.Contains(body, `controller="orderservice"`) {
		t.Errorf("metrics do not mention the orderservice controller:\n%.500s", body)
	}

	cancel()
	select {
	case err := <-done:
		if err != nil {
			t.Fatalf("run returned %v after a clean stop", err)
		}
	case <-time.After(30 * time.Second):
		t.Fatal("run did not return after its context was cancelled")
	}

	// Controller names are unique per process (they label the metrics), so a second
	// manager in this process cannot register the controller again.
	err := run(flags(), []string{"--health-probe-bind-address=0", "--metrics-bind-address=0", "--zap-log-level=error"},
		configFor(srv), func() context.Context { return ctx })
	if err == nil || !strings.Contains(err.Error(), "controller with name orderservice already exists") {
		t.Fatalf("second controller: err = %v", err)
	}
}

func TestAnUnknownFlagIsAnError(t *testing.T) {
	err := run(flags(), []string{"--no-such-flag"}, nil, nil)
	if err == nil || !strings.Contains(err.Error(), "no-such-flag") {
		t.Fatalf("err = %v", err)
	}
}

func TestAProbePortInUseStopsTheManagerBeingCreated(t *testing.T) {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	err = run(flags(), []string{"--health-probe-bind-address=" + l.Addr().String(), "--metrics-bind-address=0",
		"--zap-log-level=error"}, configFor(apiServer(t)), nil)
	if err == nil || !strings.Contains(err.Error(), "address already in use") {
		t.Fatalf("err = %v", err)
	}
}

func TestMainExitsWithOneOnAnError(t *testing.T) {
	oldArgs, oldFlags, oldExit := os.Args, flag.CommandLine, exit
	defer func() { os.Args, flag.CommandLine, exit = oldArgs, oldFlags, oldExit }()
	flag.CommandLine = flags()
	os.Args = []string{"orders-operator", "--no-such-flag"}
	code := -1
	exit = func(c int) { code = c }
	main()
	if code != 1 {
		t.Fatalf("exit code = %d, want 1", code)
	}
}
