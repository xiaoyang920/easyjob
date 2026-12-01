package com.easyjob.config;

import com.sun.net.httpserver.HttpServer;
import org.elasticsearch.client.RestClient;
import org.junit.jupiter.api.Test;
import org.springframework.boot.actuate.autoconfigure.elasticsearch.ElasticsearchRestHealthContributorAutoConfiguration;
import org.springframework.boot.actuate.health.HealthIndicator;
import org.springframework.boot.actuate.health.Status;
import org.springframework.boot.autoconfigure.AutoConfigurations;
import org.springframework.boot.autoconfigure.elasticsearch.ElasticsearchRestClientAutoConfiguration;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;

import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.Base64;

import static org.assertj.core.api.Assertions.assertThat;

class ElasticsearchConfigTests {
    @Test
    void actuatorUsesTheSameAuthenticatedRestClientAsSearch() throws Exception {
        String expected = "Basic " + Base64.getEncoder().encodeToString(
                "fixture-user:fixture-password".getBytes(StandardCharsets.UTF_8));
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/_cluster/health", exchange -> {
            try (exchange) {
                if (!expected.equals(exchange.getRequestHeaders().getFirst("Authorization"))) {
                    exchange.sendResponseHeaders(401, -1);
                    return;
                }
                byte[] body = "{\"status\":\"green\"}".getBytes(StandardCharsets.UTF_8);
                exchange.getResponseHeaders().set("Content-Type", "application/json");
                exchange.sendResponseHeaders(200, body.length);
                exchange.getResponseBody().write(body);
            }
        });
        server.start();
        try {
            new ApplicationContextRunner()
                    .withConfiguration(AutoConfigurations.of(ElasticsearchRestClientAutoConfiguration.class,
                            ElasticsearchRestHealthContributorAutoConfiguration.class))
                    .withUserConfiguration(ElasticsearchConfig.class)
                    .withPropertyValues("ES_HOST=127.0.0.1", "ES_PORT=" + server.getAddress().getPort(),
                            "ES_USERNAME=fixture-user", "ES_PASSWORD=fixture-password")
                    .run(context -> {
                        assertThat(context).hasSingleBean(RestClient.class);
                        var health = context.getBean("elasticsearchHealthContributor", HealthIndicator.class);
                        assertThat(health.health().getStatus()).isEqualTo(Status.UP);
                    });
        } finally {
            server.stop(0);
        }
    }
}
