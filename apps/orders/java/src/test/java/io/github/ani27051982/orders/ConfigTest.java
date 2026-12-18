// Unit tests of the environment defaults, shared by every language version.
//
// Author: Animesh Kumar Dubey
package io.github.ani27051982.orders;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Duration;
import java.util.Map;
import org.junit.jupiter.api.Test;

class ConfigTest {
    @Test
    void defaultsAndInvalidValues() {
        Config c = Config.fromEnv(Map.of("PORT", "", "SHUTDOWN_GRACE_SECONDS", "bad", "DRAIN_DELAY_SECONDS", "-1"));
        assertThat(c.port()).isEqualTo(8080);
        assertThat(c.shutdownGrace()).isEqualTo(Duration.ofSeconds(10));
        assertThat(c.drainDelay()).isEqualTo(Duration.ZERO);
        assertThat(c.version()).isEqualTo("dev");
        assertThat(c.greeting()).isEqualTo("hello");
    }

    @Test
    void valuesThatAreSet() {
        Config c = Config.fromEnv(Map.of("PORT", "9090", "APP_VERSION", "1.2.3", "GREETING", "hi",
                "DRAIN_DELAY_SECONDS", "2", "DATABASE_URL", "postgres://db/orders"));
        assertThat(c.port()).isEqualTo(9090);
        assertThat(c.version()).isEqualTo("1.2.3");
        assertThat(c.greeting()).isEqualTo("hi");
        assertThat(c.drainDelay()).isEqualTo(Duration.ofSeconds(2));
        assertThat(c.databaseUrl()).isEqualTo("postgres://db/orders");
        assertThat(Config.fromEnv(Map.of("PORT", "eighty")).port()).isEqualTo(8080);
        assertThat(Config.fromEnv(Map.of("STARTUP_DELAY_SECONDS", "Infinity")).startupDelay()).isEqualTo(Duration.ZERO);
    }

    @Test
    void fractionalSeconds() {
        assertThat(Config.fromEnv(Map.of("STARTUP_DELAY_SECONDS", "1.5")).startupDelay()).isEqualTo(Duration.ofMillis(1500));
    }

    @Test
    void routesAreCollapsed() {
        assertThat(RequestFilter.routeOf("/orders/42")).isEqualTo("/orders/{id}");
        assertThat(RequestFilter.routeOf("/nope")).isEqualTo("other");
        assertThat(RequestFilter.routeOf("/metrics")).isEqualTo("/metrics");
    }
}
