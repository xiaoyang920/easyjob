package com.easyjob.gateway;
import com.easyjob.security.*;
import com.nimbusds.jose.jwk.gen.RSAKeyGenerator;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.data.redis.core.ReactiveStringRedisTemplate;
import org.springframework.mock.http.server.reactive.MockServerHttpRequest;
import org.springframework.mock.web.server.MockServerWebExchange;
import org.springframework.http.HttpStatus;
import reactor.core.publisher.*;
import java.nio.file.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import com.nimbusds.jose.jwk.RSAKey;
import java.util.concurrent.atomic.AtomicBoolean;
class UnifiedIdentityTests {
    @Test void publicVideoEndpointsNeverGrantPublicationRights() {
        String id = "a".repeat(32);
        String detail = "/api/media/videos/" + id;
        assertEquals(RoutePolicy.Access.PUBLIC, RoutePolicy.access("GET", "/api/media/videos"));
        assertEquals(RoutePolicy.Access.PUBLIC, RoutePolicy.access("GET", detail));
        assertEquals(RoutePolicy.Access.PUBLIC, RoutePolicy.access("GET", detail + "/analysis"));
        assertEquals(RoutePolicy.Access.REQUIRED, RoutePolicy.access("GET", "/api/media/" + id + "/analysis"));
        assertEquals(RoutePolicy.Access.REQUIRED, RoutePolicy.access("POST", "/api/media/" + id + "/ask"));
        assertEquals(RoutePolicy.Access.OPTIONAL, RoutePolicy.access("POST", detail + "/view"));
        assertEquals(RoutePolicy.Access.OPTIONAL, RoutePolicy.access("GET", "/api/recommendation/feed"));
        assertEquals(RoutePolicy.Access.REQUIRED, RoutePolicy.access("PUT", "/api/recommendation/feedback/videos/" + id));
        assertEquals(RoutePolicy.Access.REQUIRED, RoutePolicy.access("POST", detail));
        assertEquals(RoutePolicy.Access.REQUIRED, RoutePolicy.access("PUT", "/api/media/" + id + "/publication"));
        assertEquals(RoutePolicy.Access.REQUIRED, RoutePolicy.access("DELETE", "/api/media/" + id + "/publication"));
    }

    @Test void mediaRequiresUserExceptForTicketProtectedStreams() throws Exception {
        String media = "/api/media/" + "a".repeat(32);
        assertEquals("easyjob-media", RoutePolicy.audience(media));
        assertEquals("easyjob-blog", RoutePolicy.audience("/api/mediator"));
        assertEquals(RoutePolicy.Access.REQUIRED, RoutePolicy.access("GET", "/api/media"));
        assertEquals(RoutePolicy.Access.REQUIRED, RoutePolicy.access("POST", media + "/play"));
        assertEquals(RoutePolicy.Access.REQUIRED, RoutePolicy.access("GET", media + "/content/source"));
        assertEquals(RoutePolicy.Access.REQUIRED, RoutePolicy.access("PUT", media + "/content/stream"));
        assertEquals(RoutePolicy.Access.PUBLIC, RoutePolicy.access("GET", media + "/content/master.m3u8"));
        assertEquals(RoutePolicy.Access.PUBLIC, RoutePolicy.access("HEAD", media + "/content/v1.ts"));
        assertEquals(RoutePolicy.Access.REQUIRED, RoutePolicy.access("GET", media + "/content/raw.ts"));
        MockServerHttpRequest request = MockServerHttpRequest.get(media + "/content/stream")
                .header("Range", "bytes=2-12").header("Cookie", "ej_media=test-ticket")
                .header(IdentityTokens.HEADER, "forged").build();
        AtomicBoolean reached = new AtomicBoolean();
        filter().filter(MockServerWebExchange.from(request), exchange -> {
            org.springframework.http.HttpHeaders headers = exchange.getRequest().getHeaders();
            assertEquals("ej_media=test-ticket", headers.getFirst("Cookie"));
            assertEquals("bytes=2-12", headers.getFirst("Range"));
            assertNotEquals("forged", headers.getFirst(IdentityTokens.HEADER));
            assertNotNull(headers.getFirst(IdentityTokens.HEADER));
            reached.set(true);
            return Mono.empty();
        }).block();
        assertTrue(reached.get());
    }
    @TempDir Path temp;
    @Test void limitUsesSingleAddressFromTrustedPeerOnly() throws Exception {
        var gateway = filter(mock(ReactiveStringRedisTemplate.class), new ClientLocation("172.29.253.2", ""));
        var proxy = new java.net.InetSocketAddress("172.29.253.2", 443);
        var other = new java.net.InetSocketAddress("192.0.2.5", 443);
        for (var ip : java.util.List.of("203.0.113.1", "203.0.113.2")) {
            assertEquals(ip, gateway.rateLimitIp(MockServerHttpRequest.post("/api/auth/login")
                    .remoteAddress(proxy).header(ClientLocation.CLIENT_IP_HEADER, ip).build()));
            assertEquals("192.0.2.5", gateway.rateLimitIp(MockServerHttpRequest.post("/api/auth/login")
                    .remoteAddress(other).header(ClientLocation.CLIENT_IP_HEADER, ip).build()));
        }
        assertEquals("172.29.253.2", gateway.rateLimitIp(MockServerHttpRequest.post("/api/auth/login")
                .remoteAddress(proxy).header(ClientLocation.CLIENT_IP_HEADER, "203.0.113.1", "203.0.113.2").build()));
        assertEquals("172.29.253.2", gateway.rateLimitIp(MockServerHttpRequest.post("/api/auth/login")
                .remoteAddress(proxy).header(ClientLocation.CLIENT_IP_HEADER, "invalid").build()));
    }

    @Test @SuppressWarnings("unchecked") void refreshIsSeparateWhileLoginRetainsDefaultCap() throws Exception {
        ReactiveStringRedisTemplate redis = mock(ReactiveStringRedisTemplate.class);
        when(redis.execute(any(), anyList(), anyList())).thenReturn(Flux.just(java.util.List.of(1L, 60L)));
        var gateway = filter(redis, new ClientLocation("", ""));
        for (String path : java.util.List.of("login", "refresh")) {
            gateway.filter(MockServerWebExchange.from(MockServerHttpRequest.post("/api/auth/" + path)),
                    exchange -> Mono.empty()).block();
        }
        verify(redis).execute(any(), argThat(keys -> keys.getFirst().contains("easyjob-auth.")),
                eq(java.util.List.of("20", "1200", "", "60")));
        verify(redis).execute(any(), argThat(keys -> keys.getFirst().contains("easyjob-refresh.")),
                eq(java.util.List.of("120", "7200", "", "60")));
    }

    @Test void ingressRejectsBeforeIdentityAndReturnsJson() throws Exception {
        var redis = mock(ReactiveStringRedisTemplate.class);
        when(redis.execute(any(), anyList(), anyList())).thenReturn(Flux.just(java.util.List.of(0L, 0L)));
        var request = MockServerWebExchange.from(MockServerHttpRequest.post("/api/article/create"));
        filter(redis, new ClientLocation("", "")).filter(request, exchange -> Mono.error(new AssertionError())).block();
        assertEquals(HttpStatus.TOO_MANY_REQUESTS, request.getResponse().getStatusCode());
        assertTrue(request.getResponse().getBodyAsString().block().contains("\"code\":429"));
        assertEquals("60", request.getResponse().getHeaders().getFirst("Retry-After"));
        verify(redis).execute(any(), argThat(keys -> keys.getFirst().contains("easyjob-ingress.")),
                eq(java.util.List.of("900", "54000", "", "60")));
        verifyNoMoreInteractions(redis);
    }

    @Test void blogReadBudgetStopsRequestBeforeForwarding() throws Exception {
        var redis = mock(ReactiveStringRedisTemplate.class);
        when(redis.execute(any(), anyList(), anyList())).thenReturn(Flux.just(java.util.List.of(1L, 100L)))
                .thenReturn(Flux.just(java.util.List.of(1L, 100L)))
                .thenReturn(Flux.just(java.util.List.of(0L, 0L)));
        var req = MockServerWebExchange.from(MockServerHttpRequest.get("/api/article/list"));
        filter(redis, new ClientLocation("", "")).filter(req, ignored -> Mono.error(new AssertionError())).block();
        assertEquals(HttpStatus.TOO_MANY_REQUESTS, req.getResponse().getStatusCode());
        assertEquals("1", req.getResponse().getHeaders().getFirst("Retry-After"));
        assertTrue(req.getResponse().getBodyAsString().block().contains("\"code\":429"));
        verify(redis).execute(any(), argThat(keys -> keys.getFirst().contains("easyjob-global-blog-read.")), anyList());
    }

    @Test void redisFallbackOnSecondBucketNeverAdmitsRequest() throws Exception {
        var redis = mock(ReactiveStringRedisTemplate.class);
        when(redis.execute(any(), anyList(), anyList())).thenReturn(Flux.just(java.util.List.of(1L, 100L)))
                .thenReturn(Flux.error(new IllegalStateException("offline")));
        var request = MockServerWebExchange.from(MockServerHttpRequest.get("/api/article/list"));
        filter(redis, new ClientLocation("", "")).filter(request, exchange -> Mono.error(new AssertionError())).block();
        assertEquals(HttpStatus.SERVICE_UNAVAILABLE, request.getResponse().getStatusCode());
        assertFalse(request.getResponse().getHeaders().containsKey("X-RateLimit-Remaining"));
    }

    @SuppressWarnings("unchecked") UnifiedIdentityFilter filter() throws Exception {
        ReactiveStringRedisTemplate redis = mock(ReactiveStringRedisTemplate.class);
        when(redis.execute(any(), anyList(), anyList())).thenReturn(Flux.just(java.util.List.of(1L, 60L)));
        return filter(redis, new ClientLocation("", ""));
    }
    UnifiedIdentityFilter filter(ReactiveStringRedisTemplate redis, ClientLocation location)throws Exception{RSAKey key=new RSAKeyGenerator(2048).keyID("test").generate();Path file=temp.resolve("key.json");Files.writeString(file,key.toJSONString());return new UnifiedIdentityFilter(TestLimits.create(redis),"http://127.0.0.1:1","http://127.0.0.1:1/jwks","issuer",file.toString(),"s".repeat(48),location);}
    @Test void missingCredentialIsRejectedBeforeBusiness()throws Exception{MockServerWebExchange exchange=MockServerWebExchange.from(MockServerHttpRequest.post("/api/article/create"));filter().filter(exchange,e->{fail("Business must not execute");return Mono.empty();}).block();assertEquals(HttpStatus.UNAUTHORIZED,exchange.getResponse().getStatusCode());}
    @Test void anonymousReadGetsSignedContextAndForgedHeadersAreRemoved()throws Exception{MockServerWebExchange exchange=MockServerWebExchange.from(MockServerHttpRequest.get("/api/article/list").header("X-User-Id","1").header("X-Easyjob-Identity","forged").header("X-Auth-Service-Key","forged"));filter().filter(exchange,e->{assertNull(e.getRequest().getHeaders().getFirst("X-User-Id"));assertNull(e.getRequest().getHeaders().getFirst("X-Auth-Service-Key"));assertNotEquals("forged",e.getRequest().getHeaders().getFirst(IdentityTokens.HEADER));return Mono.empty();}).block();}
    @Test void invalidOptionalCredentialDoesNotBecomeAnonymous()throws Exception{MockServerWebExchange exchange=MockServerWebExchange.from(MockServerHttpRequest.get("/api/article/list").header("Authorization","Bearer broken"));filter().filter(exchange,e->{fail("Invalid optional identity must not pass");return Mono.empty();}).block();assertEquals(HttpStatus.UNAUTHORIZED,exchange.getResponse().getStatusCode());}
    @Test void refreshIgnoresExpiredAccessAndKeepsCsrfMarkerAndCookie()throws Exception{MockServerWebExchange exchange=MockServerWebExchange.from(MockServerHttpRequest.post("/api/auth/refresh").header("Authorization","Bearer expired").header("X-Auth-Refresh","1").header("Cookie","easyjob_refresh=opaque"));filter().filter(exchange,e->{assertEquals("1",e.getRequest().getHeaders().getFirst("X-Auth-Refresh"));assertEquals("easyjob_refresh=opaque",e.getRequest().getHeaders().getFirst("Cookie"));assertNull(e.getRequest().getHeaders().getFirst("Authorization"));return Mono.empty();}).block();}
    @Test void downstreamErrorIsNotRewrittenAsAuthenticationFailure()throws Exception{UnifiedIdentityFilter filter=filter();MockServerWebExchange exchange=MockServerWebExchange.from(MockServerHttpRequest.get("/api/article/list"));assertThrows(IllegalStateException.class,()->filter.filter(exchange,e->Mono.error(new IllegalStateException("business failure"))).block());}
    @Test void encodedSearchQueryIsPreserved()throws Exception{MockServerWebExchange exchange=MockServerWebExchange.from(MockServerHttpRequest.get("/api/search?keyword=%E6%B5%8B%E8%AF%95"));filter().filter(exchange,e->{assertEquals(exchange.getRequest().getURI().getRawQuery(),e.getRequest().getURI().getRawQuery());return Mono.empty();}).block();}
    @Test void authFailureDoesNotOpenArticleCircuit(){AvailabilityFilter filter=new AvailabilityFilter();for(int i=0;i<12;i++)filter.filter(MockServerWebExchange.from(MockServerHttpRequest.post("/api/auth/login")),e->Mono.error(new IllegalStateException("auth offline"))).block();AtomicBoolean called=new java.util.concurrent.atomic.AtomicBoolean();filter.filter(MockServerWebExchange.from(MockServerHttpRequest.get("/api/article/list")),e->{called.set(true);return Mono.empty();}).block();assertTrue(called.get());}
}
