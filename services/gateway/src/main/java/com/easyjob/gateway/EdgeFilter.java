package com.easyjob.gateway;

import com.easyjob.security.SocketCredentials;
import io.jsonwebtoken.Jwts;
import io.jsonwebtoken.security.Keys;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.cloud.gateway.filter.GlobalFilter;
import org.springframework.cloud.gateway.filter.GatewayFilterChain;
import org.springframework.core.Ordered;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ServerWebExchange;
import reactor.core.publisher.Mono;
import java.nio.charset.StandardCharsets;
import java.util.UUID;
import io.jsonwebtoken.Claims;
import io.jsonwebtoken.Jws;
import org.springframework.http.server.reactive.ServerHttpRequest;

/** Edge admission only. Java remains authoritative for session revocation and business permissions. */
@Component
@org.springframework.boot.autoconfigure.condition.ConditionalOnProperty(name="easyjob.auth.enabled",havingValue="false")
public class EdgeFilter implements GlobalFilter, Ordered {
    private final GatewayLimits limits;
    private final javax.crypto.SecretKey key;
    public EdgeFilter(GatewayLimits limits, @Value("${easyjob.jwt.secret-key}") String secret) {
        this.limits=limits; key=Keys.hmacShaKeyFor(secret.getBytes(StandardCharsets.UTF_8));
        if (secret.getBytes(StandardCharsets.UTF_8).length<64)
            throw new IllegalArgumentException("Gateway JWT configuration invalid");
    }
    @Override public int getOrder() { return -200; }
    @Override public Mono<Void> filter(ServerWebExchange exchange, GatewayFilterChain chain) {
        String traceId=UUID.randomUUID().toString();
        exchange.getResponse().getHeaders().set("X-Request-Id",traceId);
        String path=exchange.getRequest().getPath().value();
        if (path.startsWith("/internal") || path.startsWith("/actuator"))
            return reject(exchange,HttpStatus.NOT_FOUND,"接口不存在");
        String bearer=exchange.getRequest().getHeaders().getFirst("Authorization");
        String token=bearer!=null && bearer.startsWith("Bearer ")?bearer.substring(7):null;
        String socketToken = SocketCredentials.blogSocket(path)
                ? SocketCredentials.bearer(exchange.getRequest().getHeaders().getOrEmpty(SocketCredentials.HEADER)) : null;
        if (token == null) token = socketToken;
        String uid=null;
        // Expired access tokens must not prevent refresh/logout using the refresh cookie.
        if (token!=null && !path.startsWith("/api/auth/")) {
            try {
                Jws<Claims> jwt=Jwts.parserBuilder().setSigningKey(key).build().parseClaimsJws(token);
                if (!"HS512".equals(jwt.getHeader().getAlgorithm())) throw new IllegalArgumentException();
                long id=((Number)jwt.getBody().get("userId")).longValue();
                if (id<=0 || jwt.getBody().getExpiration()==null) throw new IllegalArgumentException();
                uid=Long.toString(id);
            } catch (RuntimeException error) { return reject(exchange,HttpStatus.UNAUTHORIZED,"登录已过期，请重新登录"); }
        }
        ServerHttpRequest request=exchange.getRequest().mutate().headers(headers -> {
            headers.keySet().removeIf(name -> name.toLowerCase(java.util.Locale.ROOT).startsWith("x-agent-")
                || name.equalsIgnoreCase("X-User-Id") || name.equalsIgnoreCase("X-Service-Key")
                || name.equalsIgnoreCase("X-Gateway-User") || name.toLowerCase(java.util.Locale.ROOT).startsWith("x-forwarded-")
                || name.equalsIgnoreCase("Forwarded"));
            headers.set("X-Request-Id",traceId);
            if (socketToken != null) {
                headers.set(SocketCredentials.HEADER, SocketCredentials.PROTOCOL);
                headers.setBearerAuth(socketToken);
            }
        }).build();
        ServerWebExchange clean=exchange.mutate().request(request).build();
        String ip=exchange.getRequest().getRemoteAddress()==null?"unknown":exchange.getRequest().getRemoteAddress().getAddress().getHostAddress();
        String principal=uid==null?"ip:"+ip:"user:"+uid;
        Mono<Void> personal = path.startsWith("/uploads/") ? Mono.empty() : limits.business(clean, principal, false);
        return personal.then(limits.capacity(clean)).thenReturn(clean)
            .onErrorResume(error -> (error instanceof GatewayLimits.Exceeded
                ? reject(clean,HttpStatus.TOO_MANY_REQUESTS,"请求过于频繁，请稍后重试")
                : reject(clean,HttpStatus.SERVICE_UNAVAILABLE,"请求校验服务暂不可用")).then(Mono.empty()))
            .flatMap(chain::filter);
    }
    static Mono<Void> reject(ServerWebExchange exchange,HttpStatus status,String message) {
        if (exchange.getResponse().isCommitted()) return Mono.empty();
        exchange.getResponse().setStatusCode(status);
        exchange.getResponse().getHeaders().setContentType(MediaType.APPLICATION_JSON);
        exchange.getResponse().getHeaders().setCacheControl("no-store");
        if (status==HttpStatus.TOO_MANY_REQUESTS && !exchange.getResponse().getHeaders().containsKey("Retry-After"))
            exchange.getResponse().getHeaders().set("Retry-After","60");
        byte[] body=("{\"code\":"+status.value()+",\"message\":\""+message+"\",\"data\":null}").getBytes(StandardCharsets.UTF_8);
        return exchange.getResponse().writeWith(Mono.just(exchange.getResponse().bufferFactory().wrap(body)));
    }
}
