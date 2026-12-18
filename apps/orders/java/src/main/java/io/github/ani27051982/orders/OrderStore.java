// In-memory order storage (the Java version has no PostgreSQL store; see ../contract.md).
//
// Author: Animesh Kumar Dubey
package io.github.ani27051982.orders;

import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.ConcurrentSkipListMap;
import java.util.concurrent.atomic.AtomicLong;
import org.springframework.stereotype.Component;

/** Saves and reads orders, ordered by id. */
@Component
public class OrderStore {

    /** One customer order; createdAt is written as RFC 3339 UTC. */
    public record Order(long id, String item, int quantity, Instant createdAt) {
    }

    private final AtomicLong next = new AtomicLong();
    private final ConcurrentSkipListMap<Long, Order> orders = new ConcurrentSkipListMap<>();

    public Order create(String item, int quantity) {
        Order o = new Order(next.incrementAndGet(), item, quantity, Instant.now());
        orders.put(o.id(), o);
        return o;
    }

    public Optional<Order> get(long id) {
        return Optional.ofNullable(orders.get(id));
    }

    public List<Order> list() {
        return List.copyOf(orders.values());
    }

    public boolean ping() {
        return true;
    }

    public String kind() {
        return "memory";
    }
}
