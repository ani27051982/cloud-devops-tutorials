// Command probe is a HEALTHCHECK for images without a shell or curl: one GET, exit 0 on 200, 1 otherwise.
//
// Author: Animesh Kumar Dubey
//
//	probe [path]   default /healthz/ready, on 127.0.0.1:$PORT (default 8080), 2 s timeout
//
// Docker stores the first 4 KB of what it prints in the container's health log.
package main

import (
	"fmt"
	"io"
	"net/http"
	"os"
	"strings"
	"time"
)

// exit is os.Exit; the tests replace it to see the exit code without ending the test binary.
var exit = os.Exit

func main() {
	path := "/healthz/ready"
	if len(os.Args) > 1 {
		path = os.Args[1]
	}
	port := os.Getenv("PORT")
	if port == "" {
		port = "8080"
	}
	client := http.Client{Timeout: 2 * time.Second}
	resp, err := client.Get("http://127.0.0.1:" + port + path)
	if err != nil {
		fmt.Println("probe:", err)
		exit(1)
		return
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(io.LimitReader(resp.Body, 512))
	fmt.Printf("%d %s\n", resp.StatusCode, strings.TrimSpace(string(body)))
	if resp.StatusCode != http.StatusOK {
		exit(1)
	}
}
