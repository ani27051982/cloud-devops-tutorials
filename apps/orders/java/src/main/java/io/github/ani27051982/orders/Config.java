// Configuration from environment variables, with the same names and defaults in every language.
//
// Author: Animesh Kumar Dubey
package io.github.ani27051982.orders;

import java.time.Duration;
import java.util.Map;

/** Everything the service reads from its environment; invalid numbers fall back to the default. */
public record Config(int port, String version, String greeting, Duration startupDelay, Duration drainDelay,
                     Duration shutdownGrace, String databaseUrl) {

    public static Config fromEnv(Map<String, String> env) {
        return new Config(
                envInt(env, "PORT", 8080),
                envStr(env, "APP_VERSION", "dev"),
                envStr(env, "GREETING", "hello"),
                envSeconds(env, "STARTUP_DELAY_SECONDS", 0),
                envSeconds(env, "DRAIN_DELAY_SECONDS", 0),
                envSeconds(env, "SHUTDOWN_GRACE_SECONDS", 10),
                // Read but not used: the Java version keeps orders in memory (see ../contract.md).
                env.getOrDefault("DATABASE_URL", ""));
    }

    private static String envStr(Map<String, String> env, String key, String def) {
        String v = env.get(key);
        return v == null || v.isEmpty() ? def : v;
    }

    private static int envInt(Map<String, String> env, String key, int def) {
        try {
            return Integer.parseInt(env.getOrDefault(key, ""));
        } catch (NumberFormatException e) {
            return def;
        }
    }

    private static Duration envSeconds(Map<String, String> env, String key, double def) {
        double s = def;
        try {
            double v = Double.parseDouble(env.getOrDefault(key, ""));
            if (v >= 0 && Double.isFinite(v)) {
                s = v;
            }
        } catch (NumberFormatException e) {
            // keep the default
        }
        return Duration.ofMillis(Math.round(s * 1000));
    }
}
