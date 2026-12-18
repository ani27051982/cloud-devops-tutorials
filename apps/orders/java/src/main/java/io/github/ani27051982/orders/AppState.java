// Readiness flags and counters shared by the controller, the request filter and the shutdown code.
//
// Author: Animesh Kumar Dubey
package io.github.ani27051982.orders;

import java.util.Map;
import java.util.TreeMap;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.LongAdder;
import org.springframework.stereotype.Component;

@Component
public class AppState {
    final AtomicBoolean started = new AtomicBoolean();
    final AtomicBoolean draining = new AtomicBoolean();
    final AtomicLong inflight = new AtomicLong();
    final AtomicLong served = new AtomicLong();
    final AtomicLong created = new AtomicLong();
    private final ConcurrentHashMap<String, LongAdder> requests = new ConcurrentHashMap<>();

    void count(String method, String route, int status) {
        requests.computeIfAbsent(method + "|" + route + "|" + status, k -> new LongAdder()).increment();
    }

    /** Request counts by "method|route|status", sorted like the Go version. */
    Map<String, Long> requests() {
        Map<String, Long> out = new TreeMap<>();
        requests.forEach((k, v) -> out.put(k, v.sum()));
        return out;
    }
}
