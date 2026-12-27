// Unit tests of the HTTP contract (../contract.md) against the in-memory store, through MockMvc.
//
// Author: Animesh Kumar Dubey
package io.github.ani27051982.orders;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.web.servlet.MockMvc;

@SpringBootTest(properties = "logging.level.root=WARN")
@AutoConfigureMockMvc
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_EACH_TEST_METHOD)
class OrdersContractTest {
    @Autowired
    MockMvc mvc;
    @Autowired
    AppState state;

    @BeforeEach
    void ready() {
        state.started.set(true);
    }

    @Test
    void readinessFollowsStartupAndDraining() throws Exception {
        state.started.set(false);
        mvc.perform(get("/healthz/ready")).andExpect(status().is(503)).andExpect(jsonPath("$.status").value("STARTING"));
        mvc.perform(get("/healthz/live")).andExpect(status().isOk());
        state.started.set(true);
        mvc.perform(get("/healthz/ready")).andExpect(status().isOk()).andExpect(jsonPath("$.status").value("UP"));
        state.draining.set(true);
        mvc.perform(get("/healthz/ready")).andExpect(status().is(503)).andExpect(jsonPath("$.status").value("DRAINING"));
        mvc.perform(get("/healthz/live")).andExpect(status().isOk()); // draining is not dead
    }

    @Test
    void createGetList() throws Exception {
        mvc.perform(post("/orders").contentType(MediaType.APPLICATION_JSON).content("{\"item\":\"book\",\"quantity\":2}"))
                .andExpect(status().isCreated()).andExpect(header().string("Location", "/orders/1"))
                .andExpect(jsonPath("$.id").value(1)).andExpect(jsonPath("$.item").value("book"))
                .andExpect(jsonPath("$.quantity").value(2))
                .andExpect(jsonPath("$.createdAt").value(org.hamcrest.Matchers.endsWith("Z")));
        mvc.perform(get("/orders/1")).andExpect(status().isOk()).andExpect(jsonPath("$.item").value("book"));
        mvc.perform(get("/orders/99")).andExpect(status().isNotFound());
        mvc.perform(get("/orders")).andExpect(status().isOk()).andExpect(jsonPath("$.length()").value(1));
    }

    @ParameterizedTest
    @ValueSource(strings = {"{}", "{\"item\":\"\",\"quantity\":1}", "{\"item\":\"x\",\"quantity\":0}",
        "{\"item\":\"x\",\"quantity\":5000}", "not json", "{\"item\":\"x\",\"quantity\":1,\"price\":3}",
        "{\"item\":\"x\",\"quantity\":\"2\"}", "{\"item\":\"x\",\"quantity\":1} {}", "{\"item\":\"x\",\"quantity\":1.5}", "[]", ""})
    void validation(String body) throws Exception {
        mvc.perform(post("/orders").contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isBadRequest());
    }

    @Test
    void idMustBeANumber() throws Exception {
        mvc.perform(get("/orders/abc")).andExpect(status().isBadRequest());
        // digits, but more than a long holds: still "not a number" rather than a server error
        mvc.perform(get("/orders/99999999999999999999")).andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.error").value("id must be a number"));
    }

    @Test
    void readinessReportsAStoreThatIsDown() {
        OrderStore down = new OrderStore() {
            @Override
            public boolean ping() {
                return false;
            }
        };
        AppState up = new AppState();
        up.started.set(true);
        var controller = new OrdersController(Config.fromEnv(java.util.Map.of()), down, up,
                new com.fasterxml.jackson.databind.ObjectMapper());
        var reply = controller.ready();
        assertThat(reply.getStatusCode().value()).isEqualTo(503);
        assertThat(reply.getBody()).isEqualTo(java.util.Map.of("status", "DB_DOWN"));
    }

    @Test
    void versionAndMetrics() throws Exception {
        mvc.perform(get("/version")).andExpect(jsonPath("$.language").value("java"))
                .andExpect(jsonPath("$.version").value("dev")).andExpect(jsonPath("$.greeting").value("hello"))
                .andExpect(jsonPath("$.store").value("memory")).andExpect(jsonPath("$.service").value("orders"));
        mvc.perform(post("/orders").contentType(MediaType.APPLICATION_JSON).content("{\"item\":\"pen\",\"quantity\":1}"));
        mvc.perform(get("/orders/7"));
        String body = mvc.perform(get("/metrics")).andExpect(status().isOk())
                .andExpect(content().contentTypeCompatibleWith("text/plain"))
                .andReturn().getResponse().getContentAsString();
        assertThat(body).contains(
                "orders_http_requests_total{method=\"POST\",route=\"/orders\",status=\"201\"} 1",
                "orders_http_requests_total{method=\"GET\",route=\"/orders/{id}\",status=\"404\"} 1",
                "orders_created_total 1",
                "# TYPE orders_inflight_requests gauge");
    }

    @Test
    void burnClampsDuration() throws Exception {
        mvc.perform(get("/burn?ms=5")).andExpect(jsonPath("$.burnedMs").value(5));
        mvc.perform(get("/burn?ms=-3")).andExpect(jsonPath("$.burnedMs").value(100));
        // too many digits for an int: the longest burn, not an error
        mvc.perform(get("/burn?ms=99999999999")).andExpect(jsonPath("$.burnedMs").value(2000));
    }
}
