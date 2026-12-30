package com.easyjob.gateway;

import com.easyjob.security.*;
import com.nimbusds.jose.jwk.*;
import com.nimbusds.jose.jwk.gen.RSAKeyGenerator;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.data.redis.core.ReactiveStringRedisTemplate;
import org.springframework.mock.http.server.reactive.MockServerHttpRequest;
import org.springframework.mock.web.server.MockServerWebExchange;
import reactor.core.publisher.*;
import java.nio.file.*;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import com.easyjob.security.IdentityTokens.Principal;
import com.nimbusds.jose.jwk.RSAKey;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;
import org.springframework.http.server.reactive.ServerHttpRequest;
import org.springframework.security.oauth2.jwt.NimbusJwtDecoder;

class DirectAgentTests {
    @TempDir Path temp;

    @Test void gatewayIssuesAgentAudienceAndStripsExternalIdentity() throws Exception {
        RSAKey authKey=new RSAKeyGenerator(2048).keyID("auth-test").generate();
        RSAKey gatewayKey=new RSAKeyGenerator(2048).keyID("gateway-test").generate();
        Path file=temp.resolve("gateway.json");Files.writeString(file,gatewayKey.toJSONString());
        HttpServer server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        AtomicInteger checks=new java.util.concurrent.atomic.AtomicInteger();
        AtomicInteger keyFetches=new AtomicInteger();
        server.createContext("/jwks",exchange->{keyFetches.incrementAndGet();byte[] bytes=new JWKSet(authKey.toPublicJWK()).toString().getBytes(StandardCharsets.UTF_8);exchange.getResponseHeaders().set("Content-Type","application/json");exchange.sendResponseHeaders(200,bytes.length);exchange.getResponseBody().write(bytes);exchange.close();});
        server.createContext("/internal/auth/session/check",exchange->{checks.incrementAndGet();byte[] bytes=("{\"code\":200,\"data\":{\"userId\":\"7\",\"sid\":\""+"a".repeat(64)+"\",\"version\":2,\"roles\":[\"1\"]}}").getBytes(StandardCharsets.UTF_8);exchange.getResponseHeaders().set("Content-Type","application/json");exchange.sendResponseHeaders(200,bytes.length);exchange.getResponseBody().write(bytes);exchange.close();});
        server.start();
        try {
            ReactiveStringRedisTemplate redis=mock(ReactiveStringRedisTemplate.class);when(redis.execute(any(),anyList(),anyList())).thenReturn(Flux.just(java.util.List.of(1L, 60L)));
            String base="http://127.0.0.1:"+server.getAddress().getPort();
            ClientLocation location = mock(ClientLocation.class);
            when(location.resolve(any())).thenReturn("中国 / 浙江省 / 杭州市");
            UnifiedIdentityFilter filter=new UnifiedIdentityFilter(TestLimits.create(redis),base,base+"/jwks","easyjob-auth",file.toString(),"s".repeat(48),location);
            Principal p=new IdentityTokens.Principal("7","a".repeat(64),2,List.of());
            String access=IdentityTokens.issue(IdentityTokens.encoder(authKey),authKey.getKeyID(),"easyjob-auth","easyjob-api",IdentityTokens.ACCESS,p,60,null,null,null);
            NimbusJwtDecoder decoder=IdentityTokens.decoder(gatewayKey.toPublicJWK(),"easyjob-gateway","easyjob-agent",IdentityTokens.INTERNAL);
            // A cold gateway shares the public key fetch only. All sessions must be checked.
            var admitted=new AtomicInteger();
            Flux.range(0,12).flatMap(index->filter.filter(MockServerWebExchange.from(
                    MockServerHttpRequest.get("/ws/draft").header("Authorization","Bearer "+access)),
                    next->{admitted.incrementAndGet();return Mono.empty();})).then().block(Duration.ofSeconds(10));
            assertEquals(1,keyFetches.get());
            assertEquals(12,admitted.get());
            assertEquals(12,checks.getAndSet(0));
            MockServerWebExchange queryOnly = MockServerWebExchange.from(
                    MockServerHttpRequest.post("/api/agent/chat/stream?token=" + access));
            filter.filter(queryOnly, ignored -> Mono.error(new AssertionError("Query bearer accepted")))
                    .block(Duration.ofSeconds(10));
            assertEquals(org.springframework.http.HttpStatus.UNAUTHORIZED, queryOnly.getResponse().getStatusCode());
            MockServerWebExchange exchange=MockServerWebExchange.from(MockServerHttpRequest.post("/api/agent/chat/stream?token=discard")
                .header("Authorization", "Bearer " + access)
                .header("X-Agent-Key","forged").header("X-Agent-User","8").header("X-Easyjob-Identity","forged")
                .header(ClientLocation.CLIENT_IP_HEADER, "1.2.3.4"));
            filter.filter(exchange,next->{
                ServerHttpRequest request=next.getRequest();
                assertNull(request.getHeaders().getFirst("Authorization"));
                assertNull(request.getHeaders().getFirst("X-Agent-Key"));
                assertNull(request.getHeaders().getFirst("X-Agent-User"));
                assertNull(request.getHeaders().getFirst(ClientLocation.CLIENT_IP_HEADER));
                assertFalse(request.getQueryParams().containsKey("token"));
                Principal principal=IdentityTokens.forRequest(decoder,request.getHeaders().getFirst(IdentityTokens.HEADER),"POST","/api/agent/chat/stream");
                assertEquals("7",principal.userId());assertEquals(List.of("1"),principal.roles());
                assertEquals("中国 / 浙江省 / 杭州市", decoder.decode(request.getHeaders().getFirst(IdentityTokens.HEADER))
                        .getClaimAsString("approximate_location"));
                return Mono.empty();
            }).block(Duration.ofSeconds(10));
            String bearer = java.util.Base64.getUrlEncoder().withoutPadding()
                    .encodeToString(access.getBytes(StandardCharsets.US_ASCII));
            for (String path : List.of("/ws/article", "/ws/draft")) {
                MockServerWebExchange socket = MockServerWebExchange.from(MockServerHttpRequest.get(path)
                        .header("Upgrade", "websocket")
                        .header("Sec-WebSocket-Protocol", "easyjob-v1", "easyjob-bearer." + bearer));
                filter.filter(socket, next -> {
                    ServerHttpRequest request = next.getRequest();
                    assertEquals("easyjob-v1", request.getHeaders().getFirst("Sec-WebSocket-Protocol"));
                    assertNull(request.getHeaders().getFirst("Authorization"));
                    NimbusJwtDecoder blog = IdentityTokens.decoder(gatewayKey.toPublicJWK(),
                            "easyjob-gateway", "easyjob-blog", IdentityTokens.INTERNAL);
                    assertEquals("7", IdentityTokens.forRequest(blog, request.getHeaders().getFirst(IdentityTokens.HEADER),
                            "GET", path).userId());
                    return Mono.empty();
                }).block(Duration.ofSeconds(10));
            }
            assertEquals(3,checks.get());
        } finally {server.stop(0);}
    }

    @Test void agentRoutePrecedesCatchAllAndKeepsPublicPath() {
        Map document=new org.yaml.snakeyaml.Yaml().loadAs(getClass().getResourceAsStream("/application.yml"),Map.class);
        Map<?, ?> spring = (Map<?, ?>) document.get("spring");
        Map<?, ?> cloud = (Map<?, ?>) spring.get("cloud");
        Map<?, ?> gateway = (Map<?, ?>) cloud.get("gateway");
        Map<?, ?> server = (Map<?, ?>) gateway.get("server");
        Map<?, ?> webflux = (Map<?, ?>) server.get("webflux");
        List<Map<String, Object>> routes = (List<Map<String, Object>>) webflux.get("routes");
        int agent=-1,blog=-1,browserSocket=-1;
        for(int i=0;i<routes.size();i++) {
            Map<String, Object> route=routes.get(i);
            if("agent-api".equals(route.get("id"))){agent=i;assertEquals("lb://easyjob-agent",route.get("uri"));assertEquals(List.of("Path=/api/agent/**"),route.get("predicates"));assertNull(route.get("filters"));}
            if("agent-browser-websocket".equals(route.get("id"))){
                browserSocket=i;
                assertEquals("lb:ws://easyjob-agent",route.get("uri"));
                assertEquals(List.of("Path=/api/agent/browser/ws","Header=Upgrade, (?i)websocket"),route.get("predicates"));
            }
            if("blog-api".equals(route.get("id")))blog=i;
        }
        assertTrue(agent>=0&&blog>agent);
        assertTrue(browserSocket>=0&&browserSocket<agent);
        assertEquals(RoutePolicy.Access.PUBLIC,RoutePolicy.access("GET","/api/agent/browser/ws"));
        assertEquals(RoutePolicy.Access.REQUIRED,RoutePolicy.access("POST","/api/agent/browser"));
        assertEquals("easyjob-agent",RoutePolicy.audience("/api/agent/conversations"));
        assertEquals("easyjob-blog",RoutePolicy.audience("/api/admin/agent-feedback"));
        assertEquals("easyjob-auth",RoutePolicy.audience("/api/account/sessions"));
    }
}
