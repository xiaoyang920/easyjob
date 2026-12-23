package com.easyjob.gateway;

import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import io.github.resilience4j.circuitbreaker.CircuitBreakerConfig;
import org.springframework.cloud.gateway.filter.GlobalFilter;
import org.springframework.cloud.gateway.filter.GatewayFilterChain;
import org.springframework.core.Ordered;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ServerWebExchange;
import reactor.core.publisher.Mono;
import java.time.Duration;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.Consumer;
import reactor.core.publisher.SignalType;
import org.slf4j.Logger;
import org.springframework.http.HttpStatusCode;

/** No retry filter: chat, approval and publish commands must never be transparently replayed. */
@Component
public class AvailabilityFilter implements GlobalFilter, Ordered {
    private static CircuitBreakerConfig config(Duration halfOpenWait, Duration slowThreshold) { return CircuitBreakerConfig.custom()
        .slidingWindowSize(20).minimumNumberOfCalls(10).failureRateThreshold(50)
        .waitDurationInOpenState(Duration.ofSeconds(15)).permittedNumberOfCallsInHalfOpenState(3)
        .maxWaitDurationInHalfOpenState(halfOpenWait)
        .slowCallDurationThreshold(slowThreshold).slowCallRateThreshold(100).build(); }
    private final CircuitBreaker blog,agent;
    private final CircuitBreaker media=CircuitBreaker.of("media",config(Duration.ofSeconds(30), Duration.ofSeconds(10)));
    private final CircuitBreaker auth=CircuitBreaker.of("auth",config(Duration.ofSeconds(15), Duration.ofSeconds(5)));
    public AvailabilityFilter() {
        this(CircuitBreaker.of("blog",config(Duration.ofSeconds(30), Duration.ofSeconds(10))),
            CircuitBreaker.of("agent-execution",config(Duration.ofSeconds(340), Duration.ofSeconds(300))));
    }
    AvailabilityFilter(CircuitBreaker blog,CircuitBreaker agent) {
        this.blog=blog;this.agent=agent;
        Logger log=org.slf4j.LoggerFactory.getLogger(AvailabilityFilter.class);
        for(CircuitBreaker breaker:new CircuitBreaker[]{blog,agent,auth,media}) breaker.getEventPublisher().onStateTransition(event ->
            log.info("gateway_circuit name={} transition={}",event.getCircuitBreakerName(),event.getStateTransition()));
    }
    @Override public int getOrder() { return -100; }
    @Override public Mono<Void> filter(ServerWebExchange exchange,GatewayFilterChain chain) {
        Mono<Void> execution=Mono.defer(() -> chain.filter(exchange)).then(Mono.defer(() -> {
            HttpStatusCode status=exchange.getResponse().getStatusCode();
            if (status!=null && status.is5xxServerError()) return Mono.error(new UpstreamFailure());
            return Mono.<Void>empty();
        }));
        String path=exchange.getRequest().getPath().value();
        boolean startsAgent=path.matches("/api/agent/chat(/stream|/resume|/resume/stream)?");
        // Isolate AI failures; keep cancellation available and exclude long-lived sockets.
        if(!path.startsWith("/ws") && (!path.startsWith("/api/agent/") || startsAgent)) {
            CircuitBreaker breaker=com.easyjob.security.RoutePolicy.authRoute(path)?auth:startsAgent?agent:
                com.easyjob.security.RoutePolicy.mediaRoute(path)?media:blog;
            Mono<Void> upstream=execution;
            execution=Mono.defer(() -> {
                if(!breaker.tryAcquirePermission())
                    return EdgeFilter.reject(exchange,HttpStatus.SERVICE_UNAVAILABLE,"服务暂不可用，请稍后重试");
                long started=System.nanoTime();
                AtomicBoolean recorded=new AtomicBoolean();
                Consumer<Throwable> finish=error -> {
                    if(!recorded.compareAndSet(false,true)) return;
                    HttpStatusCode status=exchange.getResponse().getStatusCode();
                    if(error==null && status!=null && status.is5xxServerError()) error=new UpstreamFailure();
                    if(error==null) breaker.onSuccess(System.nanoTime()-started,TimeUnit.NANOSECONDS);
                    else breaker.onError(System.nanoTime()-started,TimeUnit.NANOSECONDS,error);
                };
                // SSE may stay open for hours. Its response headers establish
                // upstream availability; body completion must not hold a
                // half-open probe and lock every ordinary API out indefinitely.
                exchange.getResponse().beforeCommit(() -> { finish.accept(null);return Mono.empty(); });
                return upstream.doOnSuccess(ignored -> finish.accept(null))
                    .doOnError(finish)
                    .doFinally(signal -> {
                        if(signal==SignalType.CANCEL && recorded.compareAndSet(false,true)) breaker.releasePermission();
                    });
            });
        }
        return execution.onErrorResume(error -> exchange.getResponse().isCommitted()?Mono.empty():
                EdgeFilter.reject(exchange,HttpStatus.SERVICE_UNAVAILABLE,"服务暂不可用，请稍后重试"));
    }
    static class UpstreamFailure extends RuntimeException {}
}
