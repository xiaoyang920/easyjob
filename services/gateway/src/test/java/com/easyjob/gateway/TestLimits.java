package com.easyjob.gateway;

import org.springframework.cloud.gateway.filter.factory.RequestRateLimiterGatewayFilterFactory;
import org.springframework.cloud.gateway.filter.ratelimit.RedisRateLimiter;
import org.springframework.cloud.gateway.support.ConfigurationService;
import org.springframework.data.redis.core.ReactiveStringRedisTemplate;
import org.springframework.data.redis.core.script.RedisScript;
import reactor.core.publisher.Mono;

import static org.mockito.Mockito.mock;

final class TestLimits {
    static GatewayLimits create(ReactiveStringRedisTemplate redis) {
        return create(redis, 0);
    }

    @SuppressWarnings("unchecked")
    static GatewayLimits create(ReactiveStringRedisTemplate redis, int login) {
        var limiter = new RedisRateLimiter(redis, mock(RedisScript.class), mock(ConfigurationService.class));
        var factory = new RequestRateLimiterGatewayFilterFactory(limiter, exchange -> Mono.empty());
        return new GatewayLimits(factory, limiter, 300, 20, 12, 120, login, 35,
                new GatewayLimits.Capacity(300, 50, 50, 75, 25, 175));
    }
}
