package com.easyjob.gateway;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.springframework.cloud.gateway.route.Route;
import org.springframework.cloud.gateway.support.ServerWebExchangeUtils;
import org.springframework.http.HttpMethod;
import org.springframework.data.redis.core.ReactiveStringRedisTemplate;
import org.springframework.http.HttpStatus;
import org.springframework.mock.http.server.reactive.MockServerHttpRequest;
import org.springframework.mock.web.server.MockServerWebExchange;
import reactor.core.publisher.Flux;

import java.util.List;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class GlobalLimitsTests {
    private final ReactiveStringRedisTemplate redis = mock(ReactiveStringRedisTemplate.class);
    private final GatewayLimits limits = TestLimits.create(redis);

    private MockServerWebExchange request(String path) {
        return MockServerWebExchange.from(MockServerHttpRequest.get(path));
    }

    @Test void blogRoutesShareOneReadBucket() {
        when(redis.execute(any(), anyList(), anyList())).thenReturn(Flux.just(List.of(1L, 1L)))
                .thenReturn(Flux.just(List.of(0L, 0L)));
        var first = request("/api/article/list");
        var second = request("/api/category/list");
        limits.capacity(first).block();
        assertThrows(GatewayLimits.Exceeded.class, () -> limits.capacity(second).block());
        var keys = org.mockito.ArgumentCaptor.forClass(List.class);
        verify(redis, times(2)).execute(any(), keys.capture(), eq(List.of("300", "300", "", "1")));
        assertEquals(keys.getAllValues().getFirst(), keys.getAllValues().getLast());
        assertTrue(keys.getValue().getFirst().toString().contains("easyjob-global-blog-read."));
        assertEquals(HttpStatus.TOO_MANY_REQUESTS, second.getResponse().getStatusCode());
        assertEquals("1", second.getResponse().getHeaders().getFirst("Retry-After"));
    }

    @Test void rejectedSearchDoesNotSpendBlogQuota() {
        when(redis.execute(any(), anyList(), anyList())).thenReturn(Flux.just(List.of(0L, 0L)));
        var req = request("/api/search/users");
        assertThrows(GatewayLimits.Exceeded.class, () -> limits.capacity(req).block());
        assertEquals(HttpStatus.TOO_MANY_REQUESTS, req.getResponse().getStatusCode());
        verify(redis).execute(any(), argThat(keys -> keys.getFirst().contains("easyjob-global-search.")),
                eq(List.of("175", "175", "", "1")));
        verifyNoMoreInteractions(redis);
    }

    @Test void acceptedSearchStillChecksBlogReadAndClosesOnRedisError() {
        when(redis.execute(any(), anyList(), anyList())).thenReturn(Flux.just(List.of(1L, 1L)))
                .thenReturn(Flux.error(new IllegalStateException("offline")));
        var req = request("/api/search?keyword=Redis");
        assertThrows(IllegalStateException.class, () -> limits.capacity(req).block());
        verify(redis).execute(any(), argThat(keys -> keys.getFirst().contains("easyjob-global-blog-read.")),
                eq(List.of("300", "300", "", "1")));
    }

    @ParameterizedTest
    @CsvSource({
            "auth-api, POST, /api/auth/login, auth, 50",
            "auth-api, GET, /api/account/profile, auth, 50",
            "auth-api, PUT, /api/admin/accounts/9/security, auth, 50",
            "media-api, GET, /api/media/videos, media, 75",
            "media-api, POST, /api/media/submissions, media, 75",
            "agent-api, POST, /api/agent/chat/stream, agent, 25",
            "agent-browser-websocket, GET, /api/agent/browser/ws, agent, 25",
            "blog-websocket, GET, /ws/video/123, blog-read, 300",
            "blog-api, GET, /api/videos/123/comments, blog-read, 300",
            "blog-api, POST, /api/article/123/view, blog-read, 300",
            "blog-api, POST, /api/article/create, blog-write, 50",
            "blog-api, DELETE, /api/article/123, blog-write, 50"
    })
    void groupsByMatchedRoute(String routeId, String method, String path, String bucket, String rate) {
        var req = MockServerWebExchange.from(MockServerHttpRequest.method(HttpMethod.valueOf(method), path));
        var route = mock(Route.class);
        when(route.getId()).thenReturn(routeId);
        req.getAttributes().put(ServerWebExchangeUtils.GATEWAY_ROUTE_ATTR, route);
        when(redis.execute(any(), anyList(), anyList())).thenReturn(Flux.just(List.of(1L, 1L)));
        limits.capacity(req).block();
        verify(redis).execute(any(), argThat(keys -> keys.getFirst().contains("easyjob-global-" + bucket + ".")),
                eq(List.of(rate, rate, "", "1")));
        verifyNoMoreInteractions(redis);
    }

    @Test void exhaustedBlogReadsLeaveWritesAndOtherServicesAvailable() {
        when(redis.execute(any(), anyList(), anyList())).thenAnswer(call -> {
            List<String> keys = call.getArgument(1);
            return Flux.just(List.of(keys.getFirst().contains("easyjob-global-blog-read.") ? 0L : 1L, 0L));
        });
        assertThrows(GatewayLimits.Exceeded.class, () -> limits.capacity(request("/api/article/list")).block());
        limits.capacity(MockServerWebExchange.from(MockServerHttpRequest.post("/api/article/create"))).block();
        for (String path : List.of("/api/auth/jwks", "/api/agent/run-overview", "/api/media/videos")) {
            limits.capacity(request(path)).block();
        }
    }
}
