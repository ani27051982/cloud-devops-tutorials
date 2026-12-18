// Configuration from environment variables, with the same names and defaults in every language.
//
// Author: Animesh Kumar Dubey
package main

import (
	"os"
	"strconv"
	"time"
)

// Config holds everything the service reads from its environment.
type Config struct {
	Port          int           // PORT, default 8080
	Version       string        // APP_VERSION, default "dev"
	Greeting      string        // GREETING, default "hello" (the ConfigMap lessons change it)
	StartupDelay  time.Duration // STARTUP_DELAY_SECONDS, default 0: readiness stays 503 this long
	DrainDelay    time.Duration // DRAIN_DELAY_SECONDS, default 0: keep serving after SIGTERM this long
	ShutdownGrace time.Duration // SHUTDOWN_GRACE_SECONDS, default 10: max wait for in-flight requests
	DatabaseURL   string        // DATABASE_URL, empty = in-memory store
}

// ConfigFromEnv reads the configuration; invalid numbers fall back to the default.
func ConfigFromEnv() Config {
	return Config{
		Port:          envInt("PORT", 8080),
		Version:       envStr("APP_VERSION", "dev"),
		Greeting:      envStr("GREETING", "hello"),
		StartupDelay:  time.Duration(envFloat("STARTUP_DELAY_SECONDS", 0) * float64(time.Second)),
		DrainDelay:    time.Duration(envFloat("DRAIN_DELAY_SECONDS", 0) * float64(time.Second)),
		ShutdownGrace: time.Duration(envFloat("SHUTDOWN_GRACE_SECONDS", 10) * float64(time.Second)),
		DatabaseURL:   os.Getenv("DATABASE_URL"),
	}
}

func envStr(key, def string) string {
	if v, ok := os.LookupEnv(key); ok && v != "" {
		return v
	}
	return def
}

func envInt(key string, def int) int {
	if n, err := strconv.Atoi(os.Getenv(key)); err == nil {
		return n
	}
	return def
}

func envFloat(key string, def float64) float64 {
	if f, err := strconv.ParseFloat(os.Getenv(key), 64); err == nil && f >= 0 {
		return f
	}
	return def
}
