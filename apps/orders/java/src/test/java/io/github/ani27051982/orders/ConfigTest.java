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
