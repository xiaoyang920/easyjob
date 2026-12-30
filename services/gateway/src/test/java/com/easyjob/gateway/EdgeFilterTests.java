package com.easyjob.gateway;

import org.junit.jupiter.api.Test;
import org.springframework.cloud.gateway.filter.GatewayFilterChain;
import org.springframework.data.redis.core.ReactiveStringRedisTemplate;
import org.springframework.http.HttpStatus;
import org.springframework.mock.http.server.reactive.MockServerHttpRequest;
import org.springframework.mock.web.server.MockServerWebExchange;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Mono;
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class EdgeFilterTests {
    @Test void statusPollingCannotExhaustTheBudgetForBusinessActions() {
        ReactiveStringRedisTemplate redis=redis(1);
        when(redis.execute(any(),anyList(),anyList())).thenAnswer(call->{
            List<String> keys=call.getArgument(1);return Flux.just(List.of(keys.getFirst().contains("easyjob-observe.")?0L:1L, 0L));
        });
        EdgeFilter edge=new EdgeFilter(TestLimits.create(redis),SECRET);
        MockServerWebExchange polling=MockServerWebExchange.from(MockServerHttpRequest.get("/api/agent/run-overview"));
        GatewayFilterChain rejected=mock(GatewayFilterChain.class);edge.filter(polling,rejected).block();
        assertEquals(HttpStatus.TOO_MANY_REQUESTS,polling.getResponse().getStatusCode());verifyNoInteractions(rejected);
        GatewayFilterChain action=mock(GatewayFilterChain.class);when(action.filter(any())).thenReturn(Mono.empty());
        edge.filter(MockServerWebExchange.from(MockServerHttpRequest.post("/api/article/create")),action).block();verify(action).filter(any());
    }
    static final String SECRET="gateway-offline-test-secret-64-bytes-minimum-012345678901234567890123456789";
    @SuppressWarnings("unchecked") ReactiveStringRedisTemplate redis(long allowed) {
        ReactiveStringRedisTemplate redis=mock(ReactiveStringRedisTemplate.class);
        when(redis.execute(any(),anyList(),anyList())).thenReturn((Flux)Flux.just(List.of(allowed, 0L)));return redis;
    }
    @Test void stripsForgedIdentityAndForwardingHeadersBeforeRouting() {
        ReactiveStringRedisTemplate redis=redis(1);EdgeFilter edge=new EdgeFilter(TestLimits.create(redis),SECRET);
        MockServerHttpRequest request=MockServerHttpRequest.get("/api/article/list").header("X-Agent-Key","forged").header("X-Agent-User","1")
            .header("X-User-Id","1").header("X-Forwarded-For","1.2.3.4").build();
        GatewayFilterChain chain=exchange -> {
            assertNull(exchange.getRequest().getHeaders().getFirst("X-Agent-Key"));
            assertNull(exchange.getRequest().getHeaders().getFirst("X-User-Id"));
            assertNull(exchange.getRequest().getHeaders().getFirst("X-Forwarded-For"));
            assertNotNull(exchange.getRequest().getHeaders().getFirst("X-Request-Id"));
            return exchange.getResponse().setComplete();
        };
        edge.filter(MockServerWebExchange.from(request),chain).block();
        verify(redis,times(2)).execute(any(),anyList(),anyList());
    }
    @Test void invalidTokenAndInternalPathsNeverReachBackend() {
        ReactiveStringRedisTemplate redis=redis(1);EdgeFilter filter=new EdgeFilter(TestLimits.create(redis),SECRET);GatewayFilterChain chain=mock(GatewayFilterChain.class);
        MockServerWebExchange bad=MockServerWebExchange.from(MockServerHttpRequest.get("/api/agent/conversations").header("Authorization","Bearer invalid"));
        filter.filter(bad,chain).block();assertEquals(HttpStatus.UNAUTHORIZED,bad.getResponse().getStatusCode());
        MockServerWebExchange internal=MockServerWebExchange.from(MockServerHttpRequest.get("/internal/agent/drafts"));
        filter.filter(internal,chain).block();assertEquals(HttpStatus.NOT_FOUND,internal.getResponse().getStatusCode());
        verifyNoInteractions(chain,redis);
    }
    @Test void rateLimitReturns429AndDoesNotInvokeBusinessAction() {
        ReactiveStringRedisTemplate redis=redis(0);EdgeFilter filter=new EdgeFilter(TestLimits.create(redis),SECRET);GatewayFilterChain chain=mock(GatewayFilterChain.class);
        MockServerWebExchange exchange=MockServerWebExchange.from(MockServerHttpRequest.post("/api/agent/chat"));
        filter.filter(exchange,chain).block();assertEquals(HttpStatus.TOO_MANY_REQUESTS,exchange.getResponse().getStatusCode());
        assertEquals("60",exchange.getResponse().getHeaders().getFirst("Retry-After"));verifyNoInteractions(chain);
    }
    @Test void refreshIgnoresExpiredAccessTokenAndRetainsCookie() {
        ReactiveStringRedisTemplate redis=redis(1);EdgeFilter filter=new EdgeFilter(TestLimits.create(redis),SECRET);
        MockServerWebExchange exchange=MockServerWebExchange.from(MockServerHttpRequest.post("/api/auth/refresh").header("Authorization","Bearer expired").header("Cookie","refresh=opaque"));
        filter.filter(exchange,e -> {assertEquals("refresh=opaque",e.getRequest().getHeaders().getFirst("Cookie"));return e.getResponse().setComplete();}).block();
    }
    @Test void separateLoginDoesNotConsumeSharedAuth() {
        var redis = redis(1);
        var limits = TestLimits.create(redis, 32);
        limits.business(MockServerWebExchange.from(MockServerHttpRequest.post("/api/auth/login")), "ip:local", true).block();
        verify(redis).execute(any(), argThat(keys -> keys.getFirst().contains("easyjob-login.")),
                eq(List.of("32", "1920", "", "60")));
        verifyNoMoreInteractions(redis);
    }

    @Test void resumeSpendsGeneralThenChatForSameUserAndCannotReachBackendWhenDenied() {
        var redis = redis(1);
        when(redis.execute(any(),anyList(),anyList())).thenReturn(Flux.just(List.of(1L, 900L)))
                .thenReturn(Flux.just(List.of(0L, 0L)));
        var request = MockServerWebExchange.from(MockServerHttpRequest.post("/api/agent/chat/resume/stream"));
        var key = org.mockito.ArgumentCaptor.forClass(List.class);
        assertThrows(GatewayLimits.Exceeded.class,
                () -> TestLimits.create(redis).business(request, "user:17", true).block());
        var order = inOrder(redis);
        order.verify(redis).execute(any(), key.capture(), eq(List.of("300", "2100", "", "60")));
        order.verify(redis).execute(any(), key.capture(), eq(List.of("12", "720", "", "60")));
        var api = key.getAllValues().getFirst().getFirst().toString();
        assertTrue(api.matches("request_rate_limiter[.][{]easyjob-api[.][a-f0-9]{64}[}][.]tokens"));
        assertEquals(api.replace("easyjob-api.", "easyjob-ai."), key.getValue().getFirst());
    }

    @Test void stopDoesNotSpendAiStartBudget() {
        ReactiveStringRedisTemplate redis=redis(1);EdgeFilter filter=new EdgeFilter(TestLimits.create(redis),SECRET);
        filter.filter(MockServerWebExchange.from(MockServerHttpRequest.post("/api/agent/chat/11/cancel")),e -> e.getResponse().setComplete()).block();
        verify(redis,times(2)).execute(any(),anyList(),anyList());
    }
    @Test void redisFailureFailsClosedWithoutRunningMutation() {
        ReactiveStringRedisTemplate redis=redis(1);when(redis.execute(any(),anyList(),anyList())).thenReturn(Flux.error(new IllegalStateException("offline")));
        EdgeFilter filter=new EdgeFilter(TestLimits.create(redis),SECRET);GatewayFilterChain chain=mock(GatewayFilterChain.class);
        MockServerWebExchange exchange=MockServerWebExchange.from(MockServerHttpRequest.post("/api/article/create"));
        filter.filter(exchange,chain).block();assertEquals(HttpStatus.SERVICE_UNAVAILABLE,exchange.getResponse().getStatusCode());verifyNoInteractions(chain);
    }
    @Test void aiCircuitDoesNotBlockArticleReadOrCancel() {
        AvailabilityFilter filter=new AvailabilityFilter();GatewayFilterChain failed=mock(GatewayFilterChain.class);
        when(failed.filter(any())).thenReturn(Mono.error(new IllegalStateException("unavailable")));
        for(int i=0;i<12;i++)filter.filter(MockServerWebExchange.from(MockServerHttpRequest.post("/api/agent/chat")),failed).block();
        verify(failed,times(10)).filter(any());
        GatewayFilterChain healthy=mock(GatewayFilterChain.class);when(healthy.filter(any())).thenReturn(Mono.empty());
        filter.filter(MockServerWebExchange.from(MockServerHttpRequest.get("/api/article/list")),healthy).block();
        filter.filter(MockServerWebExchange.from(MockServerHttpRequest.post("/api/agent/chat/11/cancel")),healthy).block();
        verify(healthy,times(2)).filter(any());
    }
    @Test void breakerStopsCallingUnavailableBackendWithoutRetryingCommands() {
        AvailabilityFilter filter=new AvailabilityFilter();GatewayFilterChain chain=mock(GatewayFilterChain.class);when(chain.filter(any())).thenReturn(Mono.error(new IllegalStateException("offline")));
        for(int i=0;i<12;i++) {
            MockServerWebExchange exchange=MockServerWebExchange.from(MockServerHttpRequest.post("/api/agent/chat"));
            filter.filter(exchange,chain).block();assertEquals(HttpStatus.SERVICE_UNAVAILABLE,exchange.getResponse().getStatusCode());
        }
        verify(chain,times(10)).filter(any());
    }
}
