// The container health check for ECS: the orders image is distroless (no shell, no curl),
// so the probe is this static binary, run as ["CMD", "/healthcheck"].
// Author: Animesh Kumar Dubey
//
// Exit 0 when GET http://127.0.0.1:$PORT/healthz/ready answers 200 within 2 s, 1 otherwise.
package main

import (
	"fmt"
	"net/http"
	"os"
	"time"
)

func main() {
	port := os.Getenv("PORT")
	if port == "" {
		port = "8080"
	}
	client := http.Client{Timeout: 2 * time.Second}
	resp, err := client.Get("http://127.0.0.1:" + port + "/healthz/ready")
	if err != nil {
		fmt.Fprintln(os.Stderr, "unhealthy:", err)
		os.Exit(1)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		fmt.Fprintln(os.Stderr, "unhealthy: status", resp.StatusCode)
		os.Exit(1)
	}
}
