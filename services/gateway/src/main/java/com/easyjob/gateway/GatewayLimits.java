package com.easyjob.gateway;

import com.easyjob.security.RoutePolicy;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.cloud.gateway.route.Route;
import org.springframework.cloud.gateway.support.ServerWebExchangeUtils;
import org.springframework.cloud.gateway.filter.GatewayFilter;
import org.springframework.cloud.gateway.filter.factory.RequestRateLimiterGatewayFilterFactory;
import org.springframework.cloud.gateway.filter.ratelimit.RedisRateLimiter;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.server.reactive.ServerHttpResponseDecorator;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ServerWebExchange;
import reactor.core.publisher.Mono;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HexFormat;

/** Shared budgets span multiple physical routes, including WebSocket handshakes. */
@Component
@EnableConfigurationProperties(GatewayLimits.Capacity.class)
final class GatewayLimits {
    @ConfigurationProperties("easyjob.gateway")
    record Capacity(int blogReadQps, int blogWriteQps, int authQps, int mediaQps, int agentQps, int searchQps) {}

    private static final String KEY = GatewayLimits.class.getName() + ".key";
    private static final int COST = 60;
    private final RequestRateLimiterGatewayFilterFactory factory;
    private final RedisRateLimiter redis;
    private final GatewayFilter ingress, api, observe, auth, login, refresh, ai;
    private final GatewayFilter blogRead, blogWrite, authService, mediaService, agentService, search;

    GatewayLimits(RequestRateLimiterGatewayFilterFactory factory, RedisRateLimiter redis,
                  @Value("${easyjob.gateway.api-per-minute:300}") int general,
                  @Value("${easyjob.gateway.auth-per-minute:20}") int authentication,
                  @Value("${easyjob.gateway.ai-per-minute:12}") int chat,
                  @Value("${easyjob.gateway.refresh-per-minute:120}") int renewal,
                  @Value("${easyjob.gateway.login-per-minute:0}") int password,
                  @Value("${easyjob.gateway.api-burst:35}") int burst,
                  Capacity capacity) {
        this.factory = factory;
        this.redis = redis;
        if (!redis.isIncludeHeaders()) {
            throw new IllegalStateException("Redis rate limit headers required to detect failures");
        }
        ingress = bucket("ingress", Math.max(Math.multiplyExact(general, 3), authentication));
        api = bucket("api", general, Math.multiplyExact(Math.min(burst, general), COST), COST);
        observe = bucket("observe", general);
        auth = bucket("auth", authentication);
        login = password > 0 ? bucket("login", password) : auth;
        refresh = bucket("refresh", renewal);
        ai = bucket("ai", chat);
        blogRead = shared("blog-read", capacity.blogReadQps());
        blogWrite = shared("blog-write", capacity.blogWriteQps());
        authService = shared("auth", capacity.authQps());
        mediaService = shared("media", capacity.mediaQps());
        agentService = shared("agent", capacity.agentQps());
        search = shared("search", capacity.searchQps());
    }

    private GatewayFilter shared(String name, int qps) {
        return bucket("global-" + name, qps, qps, 1);
    }

    private GatewayFilter bucket(String name, int perMinute) {
        // N tokens/second at 60 tokens/request gives N requests/minute, even for N < 60.
        return bucket(name, perMinute, Math.multiplyExact(perMinute, COST), COST);
    }

    private GatewayFilter bucket(String name, int rate, int capacity, int cost) {
        // A sub-second bucket can expire before the next refill in the Spring Redis script.
        if (rate < 1 || capacity < Math.max(rate, cost)) {
            throw new IllegalArgumentException("Invalid gateway rate or burst: " + name);
        }
        String id = "easyjob-" + name;
        redis.getConfig().put(id, new RedisRateLimiter.Config()
                .setReplenishRate(rate).setBurstCapacity(capacity).setRequestedTokens(cost));
        var config = new RequestRateLimiterGatewayFilterFactory.Config()
                .setRateLimiter(redis).setKeyResolver(exchange -> Mono.just(exchange.getRequiredAttribute(KEY)));
        config.setRouteId(id);
        return factory.apply(config);
    }

    // Check after personal limits, before RSA signing or forwarding upstream.
    Mono<Void> capacity(ServerWebExchange exchange) {
        String path = exchange.getRequest().getPath().value();
        Route route = exchange.getAttribute(ServerWebExchangeUtils.GATEWAY_ROUTE_ATTR);
        // Group HTTP and WebSocket routes even when the upstream is configured by URL.
        String service = route == null ? RoutePolicy.audience(path) : switch (route.getId()) {
            case "auth-api" -> "easyjob-auth";
            case "media-api" -> "easyjob-media";
            case "agent-api", "agent-browser-websocket" -> "easyjob-agent";
            case "blog-api", "blog-websocket" -> "easyjob-blog";
            default -> RoutePolicy.audience(path);
        };
        GatewayFilter budget = switch (service) {
            case "easyjob-auth" -> authService;
            case "easyjob-media" -> mediaService;
            case "easyjob-agent" -> agentService;
            default -> switch (exchange.getRequest().getMethod().name()) {
                case "GET", "HEAD", "OPTIONS" -> blogRead;
                // Public article impressions should not consume the draft/save budget.
                case "POST" -> path.matches("/api/article/[0-9]+/view") ? blogRead : blogWrite;
                default -> blogWrite;
            };
        };
        Mono<Void> admitted = check(exchange, budget, "cluster");
        if (path.equals("/api/search") || path.startsWith("/api/search/")) {
            admitted = check(exchange, search, "cluster").then(admitted);
        }
        return admitted.doOnError(Exceeded.class,
                ignored -> exchange.getResponse().getHeaders().set(HttpHeaders.RETRY_AFTER, "1"));
    }

    Mono<Void> ingress(ServerWebExchange exchange, String ip) {
        return check(exchange, ingress, "ip:" + ip);
    }

    Mono<Void> business(ServerWebExchange exchange, String principal, boolean unified) {
        String path = exchange.getRequest().getPath().value();
        String method = exchange.getRequest().getMethod().name();
        GatewayFilter budget = api;
        if (unified && "POST".equals(method) && path.equals("/api/auth/refresh")) {
            budget = refresh;
        } else if (unified && "POST".equals(method) && path.equals("/api/auth/login")) {
            budget = login;
        } else if (unified ? RoutePolicy.authRoute(path) : path.startsWith("/api/auth/")) {
            budget = auth;
        } else if ("GET".equals(method) && (path.equals("/api/agent/run-overview")
                || path.equals("/api/notification/unread-count") || path.equals("/api/chat/total-unread-count")
                || path.matches("/api/agent/runs/[^/]+") || path.matches("/api/agent/conversations/[^/]+/run"))) {
            budget = observe;
        }
        Mono<Void> allowed = check(exchange, budget, principal);
        // Cancellation and status requests remain usable after exhausting the chat budget.
        return path.matches("/api/agent/chat(/stream|/resume|/resume/stream)?")
                ? allowed.then(check(exchange, ai, principal)) : allowed;
    }

    static final class Exceeded extends RuntimeException {
        // Expected under overload, no stack trace allocation on the event loop.
        Exceeded() { super(null, null, false, false); }
    }

    private Mono<Void> check(ServerWebExchange exchange, GatewayFilter filter, String principal) {
        return Mono.defer(() -> {
            exchange.getAttributes().put(KEY, digest(principal));
            // Each phase needs its own headers. Keep the existing JSON error contract and
            // don't expose raw token counts or multiple conflicting limits to clients.
            var response = new ServerHttpResponseDecorator(exchange.getResponse()) {
                private final HttpHeaders headers = new HttpHeaders();
                @Override public HttpHeaders getHeaders() { return headers; }
                @Override public Mono<Void> setComplete() {
                    return Mono.error(getStatusCode() == HttpStatus.TOO_MANY_REQUESTS
                            ? new Exceeded() : new IllegalStateException("Missing rate limit key"));
                }
            };
            return filter.filter(exchange.mutate().response(response).build(), allowed -> {
                // SCG 4.3 reports Redis errors as allowed with remaining=-1. Fail closed.
                String remaining = response.getHeaders().getFirst(redis.getRemainingHeader());
                if (remaining == null || Long.parseLong(remaining) < 0) {
                    return Mono.error(new IllegalStateException("Redis rate limit unavailable"));
                }
                return Mono.empty();
            });
        });
    }

    private static String digest(String principal) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(principal.getBytes(StandardCharsets.UTF_8)));
        } catch (java.security.NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }
}
