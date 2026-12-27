// HTTP handlers, probes, metrics and the CPU-burn endpoint (the contract is ../contract.md).
//
// Author: Animesh Kumar Dubey
package io.github.ani27051982.orders;

import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.http.HttpServletRequest;
import java.io.IOException;
import java.net.InetAddress;
import java.net.URI;
import java.net.UnknownHostException;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class OrdersController {
    private static final Pattern NUMBER = Pattern.compile("[+-]?[0-9]+");
    private static final int MAX_BODY = 1 << 16;
    private static final String BAD_BODY = "body must be {\"item\": string, \"quantity\": int}";
    private static final MediaType PROMETHEUS = MediaType.parseMediaType("text/plain; version=0.0.4");

    private final Config cfg;
    private final OrderStore store;
    private final AppState state;
    private final ObjectMapper json;

    public OrdersController(Config cfg, OrderStore store, AppState state, ObjectMapper json) {
        this.cfg = cfg;
        this.store = store;
        this.state = state;
        this.json = json;
    }

    private static ResponseEntity<Object> reply(int status, Object body) {
        return ResponseEntity.status(status).contentType(MediaType.APPLICATION_JSON).body(body);
    }

    private static ResponseEntity<Object> error(int status, String message) {
        return reply(status, Map.of("error", message));
    }

    @GetMapping("/healthz/live")
    public ResponseEntity<Object> live() {
        return reply(200, Map.of("status", "UP"));
    }

    @GetMapping("/healthz/ready")
    public ResponseEntity<Object> ready() {
        if (state.draining.get()) {
            return reply(503, Map.of("status", "DRAINING"));
        }
        if (!state.started.get()) {
            return reply(503, Map.of("status", "STARTING"));
        }
        if (!store.ping()) {
            return reply(503, Map.of("status", "DB_DOWN"));
        }
        return reply(200, Map.of("status", "UP"));
    }

    @GetMapping("/version")
    public ResponseEntity<Object> version() throws UnknownHostException {
        Map<String, String> v = new LinkedHashMap<>();
        v.put("service", "orders");
        v.put("language", "java");
        v.put("version", cfg.version());
        v.put("greeting", cfg.greeting());
        v.put("hostname", InetAddress.getLocalHost().getHostName());
        v.put("store", store.kind());
        return reply(200, v);
    }

    @GetMapping("/orders")
    public ResponseEntity<Object> list() {
        return reply(200, store.list());
    }

    /** Reads the raw body whatever the Content-Type says (like Go), so `curl -d` works too. */
    @PostMapping("/orders")
    public ResponseEntity<Object> create(HttpServletRequest request) throws IOException {
        byte[] body = request.getInputStream().readNBytes(MAX_BODY + 1);
        if (body.length == 0 || body.length > MAX_BODY) {
            return error(400, BAD_BODY);
        }
        JsonNode node;
        try {
            node = json.readerFor(JsonNode.class).with(DeserializationFeature.FAIL_ON_TRAILING_TOKENS).readValue(body);
        } catch (IOException e) {
            return error(400, BAD_BODY);
        }
        if (node == null || !node.isObject() || !onlyKnownFields(node)) {
            return error(400, BAD_BODY);
        }
        JsonNode item = node.path("item");
        JsonNode quantity = node.path("quantity");
        if (!(item.isMissingNode() || item.isTextual())
                || !(quantity.isMissingNode() || quantity.isIntegralNumber() && quantity.canConvertToInt())) {
            return error(400, BAD_BODY);
        }
        String it = item.asText("").strip();
        int q = quantity.asInt(0);
        if (it.isEmpty() || it.length() > 100 || q < 1 || q > 1000) {
            return error(400, "item 1-100 chars, quantity 1-1000");
        }
        OrderStore.Order o = store.create(it, q);
        state.created.incrementAndGet();
        return ResponseEntity.created(URI.create("/orders/" + o.id())).contentType(MediaType.APPLICATION_JSON).body(o);
    }

    private static boolean onlyKnownFields(JsonNode node) {
        Set<String> known = Set.of("item", "quantity");
        for (Iterator<String> it = node.fieldNames(); it.hasNext(); ) {
            if (!known.contains(it.next())) {
                return false;
            }
        }
        return true;
    }

    @GetMapping("/orders/{id}")
    public ResponseEntity<Object> get(@PathVariable String id) {
        if (!NUMBER.matcher(id).matches()) {
            return error(400, "id must be a number");
        }
        long n;
        try {
            n = Long.parseLong(id);
        } catch (NumberFormatException e) {
            return error(400, "id must be a number");
        }
        return store.get(n).<ResponseEntity<Object>>map(o -> reply(200, o))
                .orElseGet(() -> error(404, "order not found"));
    }

    /** Spins the CPU for ?ms= milliseconds (1-2000, default 100): load for the autoscaling lessons. */
    @GetMapping("/burn")
    public ResponseEntity<Object> burn(@RequestParam(name = "ms", required = false) String ms) {
        int n = 100;
        if (ms != null && NUMBER.matcher(ms).matches()) {
            try {
                n = Integer.parseInt(ms);
            } catch (NumberFormatException e) {
                n = 2000;
            }
        }
        n = n < 1 ? 100 : Math.min(n, 2000);
        long deadline = System.nanoTime() + n * 1_000_000L;
        int x = 0;
        while (System.nanoTime() < deadline) {
            for (int i = 0; i < 10000; i++) {
                x ^= i * 31;
            }
        }
        return reply(200, Map.of("burnedMs", n, "checksum", x & 1));
    }

    /** The Prometheus text format written by hand: no client library, so the format is visible. */
    @GetMapping("/metrics")
    public ResponseEntity<String> metrics() {
        StringBuilder b = new StringBuilder();
        b.append("# HELP orders_http_requests_total HTTP requests by method, route and status.\n");
        b.append("# TYPE orders_http_requests_total counter\n");
        state.requests().forEach((k, v) -> {
            String[] p = k.split("\\|", 3);
            b.append("orders_http_requests_total{method=\"").append(p[0]).append("\",route=\"").append(p[1])
                    .append("\",status=\"").append(p[2]).append("\"} ").append(v).append('\n');
        });
        b.append("# HELP orders_created_total Orders created since start.\n");
        b.append("# TYPE orders_created_total counter\n");
        b.append("orders_created_total ").append(state.created.get()).append('\n');
        b.append("# HELP orders_inflight_requests Requests being served now.\n");
        b.append("# TYPE orders_inflight_requests gauge\n");
        b.append("orders_inflight_requests ").append(state.inflight.get()).append('\n');
        return ResponseEntity.ok().contentType(PROMETHEUS).body(b.toString());
    }
}
