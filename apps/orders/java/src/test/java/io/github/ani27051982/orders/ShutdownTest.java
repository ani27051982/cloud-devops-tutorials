// Unit tests of the drain on SIGTERM (OrdersApplication.shutdown) and the startup delay, on a real context.
//
// Author: Animesh Kumar Dubey
//
// main() itself only wires Spring and installs the TERM/INT handlers that call shutdown();
// the integration tests send real signals to the container. Here shutdown() runs directly.
package io.github.ani27051982.orders;

import static org.assertj.core.api.Assertions.assertThat;

import java.io.BufferedReader;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.OptionalInt;
import java.util.concurrent.CompletableFuture;
import org.junit.jupiter.api.Test;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.boot.web.context.WebServerApplicationContext;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.context.support.GenericApplicationContext;

class ShutdownTest {
    static ConfigurableApplicationContext start(String grace) {
        return new SpringApplication(OrdersApplication.class).run("--server.port=0", "--logging.level.root=WARN",
                "--spring.lifecycle.timeout-per-shutdown-phase=" + grace);
    }

    static Config config(Duration drain, Duration grace) {
        return new Config(0, "dev", "hello", Duration.ZERO, drain, grace, "");
    }

    @Test
    void drainsThenClosesAndExitsZero() {
        ConfigurableApplicationContext ctx = start("5s");
        AppState state = ctx.getBean(AppState.class);
        assertThat(state.started.get()).as("no startup delay: ready at once").isTrue();
        long begin = System.nanoTime();
        OptionalInt code = OrdersApplication.shutdown(ctx, config(Duration.ofMillis(300), Duration.ofSeconds(5)), "SIGTERM");
        assertThat(code).hasValue(0);
        assertThat(state.draining.get()).isTrue();
        assertThat(ctx.isActive()).isFalse();
        assertThat(Duration.ofNanos(System.nanoTime() - begin)).isGreaterThanOrEqualTo(Duration.ofMillis(300))
                .as("the drain delay is kept, the grace period is not waited out").isLessThan(Duration.ofSeconds(5));
    }

    @Test
    void aSecondSignalWhileDrainingChangesNothing() {
        ConfigurableApplicationContext ctx = start("5s");
        try {
            ctx.getBean(AppState.class).draining.set(true);
            assertThat(OrdersApplication.shutdown(ctx, config(Duration.ZERO, Duration.ofSeconds(5)), "SIGINT"))
                    .as("no exit code: the process must not end yet").isEmpty();
            assertThat(ctx.isActive()).as("the first signal's shutdown owns the context").isTrue();
        } finally {
            ctx.close();
        }
    }

    /** The same with real signals: the second one must not end the process while it drains. */
    @Test
    void aSecondSignalDoesNotCutTheDrainShort() throws Exception {
        ProcessBuilder b = new ProcessBuilder(ProcessHandle.current().info().command().orElseThrow(),
                "-cp", System.getProperty("java.class.path"), OrdersApplication.class.getName(), "--server.port=0");
        b.environment().put("DRAIN_DELAY_SECONDS", "2");
        Process p = b.redirectErrorStream(true).start();
        try (BufferedReader out = p.inputReader()) {
            String line = out.readLine();
            while (line != null && !line.contains("\"listening\"")) {
                line = out.readLine();
            }
            Thread.sleep(500); // the handlers are installed right after this line
            long begin = System.nanoTime();
            p.toHandle().destroy(); // SIGTERM
            Thread.sleep(500);
            p.toHandle().destroy();
            String rest = String.join("\n", out.lines().toList());
            assertThat(p.waitFor()).isZero();
            assertThat(rest).contains("shutdown complete");
            assertThat(Duration.ofNanos(System.nanoTime() - begin)).isGreaterThanOrEqualTo(Duration.ofSeconds(2));
        } finally {
            p.destroyForcibly();
        }
    }

    @Test
    void aRequestStillRunningAtTheEndOfTheGracePeriodExitsOne() throws Exception {
        ConfigurableApplicationContext ctx = start("300ms");
        AppState state = ctx.getBean(AppState.class);
        int port = ((WebServerApplicationContext) ctx).getWebServer().getPort();
        HttpClient http = HttpClient.newHttpClient();
        CompletableFuture<HttpResponse<String>> burn = http.sendAsync(
                HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + "/burn?ms=2000")).build(),
                HttpResponse.BodyHandlers.ofString());
        long deadline = System.nanoTime() + Duration.ofSeconds(10).toNanos();
        while (state.inflight.get() == 0 && System.nanoTime() < deadline) {
            Thread.sleep(10);
        }
        assertThat(state.inflight.get()).isEqualTo(1);
        assertThat(OrdersApplication.shutdown(ctx, config(Duration.ZERO, Duration.ofMillis(300)), "SIGTERM")).hasValue(1);
        burn.handle((r, e) -> null).get();
    }

    @Test
    void readinessWaitsForTheStartupDelay() throws Exception {
        try (GenericApplicationContext ctx = new GenericApplicationContext()) {
            AppState state = new AppState();
            ctx.registerBean(Config.class,
                    () -> new Config(0, "dev", "hello", Duration.ofMillis(200), Duration.ZERO, Duration.ZERO, ""));
            ctx.registerBean(AppState.class, () -> state);
            ctx.refresh();
            new OrdersApplication().startupDelay(
                    new ApplicationReadyEvent(new SpringApplication(), new String[0], ctx, Duration.ZERO));
            assertThat(state.started.get()).as("still warming up").isFalse();
            long deadline = System.nanoTime() + Duration.ofSeconds(5).toNanos();
            while (!state.started.get() && System.nanoTime() < deadline) {
                Thread.sleep(10);
            }
            assertThat(state.started.get()).isTrue();
        }
    }
}
