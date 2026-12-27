// The orders service in Java: Spring Boot wiring, the startup delay and the SIGTERM drain.
//
// Author: Animesh Kumar Dubey
//
// The JVM's default reaction to SIGTERM is to run shutdown hooks and exit with 143.
// The contract asks for a drain and exit 0, so main() installs its own TERM and INT
// handlers: readiness turns 503, the service keeps serving for DRAIN_DELAY_SECONDS,
// then the context closes (graceful Tomcat shutdown: stop accepting, wait up to
// SHUTDOWN_GRACE_SECONDS for in-flight requests), and the process exits 0, or 1 when
// requests were still running at the end of the grace period.
package io.github.ani27051982.orders;

import java.util.Map;
import java.util.OptionalInt;
import java.util.concurrent.atomic.AtomicLong;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.context.annotation.Bean;
import org.springframework.context.event.EventListener;
import sun.misc.Signal;

@SpringBootApplication
public class OrdersApplication {
    private static final Logger LOG = LoggerFactory.getLogger("orders");

    public static void main(String[] args) {
        Config cfg = Config.fromEnv(System.getenv());
        SpringApplication app = new SpringApplication(OrdersApplication.class);
        app.setDefaultProperties(Map.of(
                "server.port", cfg.port(),
                "spring.lifecycle.timeout-per-shutdown-phase", cfg.shutdownGrace().toMillis() + "ms"));
        ConfigurableApplicationContext ctx = app.run(args);
        LOG.atInfo().addKeyValue("port", cfg.port()).addKeyValue("store", "memory").log("listening");
        for (String sig : new String[] {"TERM", "INT"}) {
            Signal.handle(new Signal(sig), s -> Thread.ofPlatform().name("shutdown")
                    .start(() -> shutdown(ctx, cfg, "SIG" + s.getName()).ifPresent(System::exit)));
        }
    }

    /** Drains and closes the context; returns the exit code, or nothing when a shutdown is already running. */
    static OptionalInt shutdown(ConfigurableApplicationContext ctx, Config cfg, String signal) {
        AppState state = ctx.getBean(AppState.class);
        if (state.draining.getAndSet(true)) {
            return OptionalInt.empty(); // a second signal while draining changes nothing: no exit
        }
        LOG.atInfo().addKeyValue("signal", signal).addKeyValue("inflight", state.inflight.get())
                .log("shutdown started");
        try {
            Thread.sleep(cfg.drainDelay());
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
        // close() stops accepting and waits up to the grace period; when the period ends with requests
        // still running, Tomcat is stopped anyway. Look at the in-flight count at that moment.
        AtomicLong leftAtDeadline = new AtomicLong();
        Thread watch = Thread.ofVirtual().start(() -> {
            try {
                Thread.sleep(cfg.shutdownGrace());
                leftAtDeadline.set(state.inflight.get());
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        });
        ctx.close();
        watch.interrupt();
        if (leftAtDeadline.get() > 0) {
            LOG.atError().addKeyValue("inflight", leftAtDeadline.get()).log("shutdown timed out");
            return OptionalInt.of(1);
        }
        LOG.atInfo().addKeyValue("served", state.served.get()).log("shutdown complete");
        return OptionalInt.of(0);
    }

    @Bean
    Config config() {
        return Config.fromEnv(System.getenv());
    }

    /** Keeps readiness failing for STARTUP_DELAY_SECONDS, like a service warming a cache. */
    @EventListener(ApplicationReadyEvent.class)
    void startupDelay(ApplicationReadyEvent event) {
        Config cfg = event.getApplicationContext().getBean(Config.class);
        AppState state = event.getApplicationContext().getBean(AppState.class);
        Runnable markStarted = () -> {
            state.started.set(true);
            LOG.atInfo().addKeyValue("startupDelaySeconds", cfg.startupDelay().toMillis() / 1000.0).log("ready");
        };
        if (cfg.startupDelay().isZero()) {
            markStarted.run();
            return;
        }
        Thread.ofVirtual().start(() -> {
            try {
                Thread.sleep(cfg.startupDelay());
                markStarted.run();
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        });
    }
}
