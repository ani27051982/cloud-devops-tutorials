// Counts requests per route and status, tracks in-flight requests and logs each call.
//
// Author: Animesh Kumar Dubey
package io.github.ani27051982.orders;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.util.Set;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

@Component
public class RequestFilter extends OncePerRequestFilter {
    private static final Logger LOG = LoggerFactory.getLogger("orders");
    private static final Set<String> ROUTES =
            Set.of("/healthz/live", "/healthz/ready", "/version", "/orders", "/burn", "/metrics");

    private final AppState state;

    public RequestFilter(AppState state) {
        this.state = state;
    }

    /** Collapses ids so metrics have a bounded number of label values. */
    static String routeOf(String path) {
        if (path.startsWith("/orders/")) {
            return "/orders/{id}";
        }
        return ROUTES.contains(path) ? path : "other";
    }

    @Override
    protected void doFilterInternal(HttpServletRequest req, HttpServletResponse res, FilterChain chain)
            throws ServletException, IOException {
        state.inflight.incrementAndGet();
        long start = System.nanoTime();
        int status = 500;
        try {
            chain.doFilter(req, res);
            status = res.getStatus();
        } finally {
            state.inflight.decrementAndGet();
            state.served.incrementAndGet();
            String route = routeOf(req.getRequestURI());
            state.count(req.getMethod(), route, status);
            if (!route.startsWith("/healthz") && !route.equals("/metrics")) {
                LOG.atInfo().addKeyValue("method", req.getMethod()).addKeyValue("path", req.getRequestURI())
                        .addKeyValue("status", status)
                        .addKeyValue("durationMs", (System.nanoTime() - start) / 1_000_000).log("request");
            }
        }
    }
}
