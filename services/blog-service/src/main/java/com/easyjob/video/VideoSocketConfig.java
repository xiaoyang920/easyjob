package com.easyjob.video;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.data.redis.connection.RedisConnectionFactory;
import org.springframework.data.redis.listener.ChannelTopic;
import org.springframework.data.redis.listener.RedisMessageListenerContainer;
import org.springframework.scheduling.concurrent.ThreadPoolTaskExecutor;
import org.springframework.web.socket.config.annotation.WebSocketConfigurer;
import org.springframework.web.socket.config.annotation.WebSocketHandlerRegistry;

@Configuration
public class VideoSocketConfig implements WebSocketConfigurer {
    private final VideoEvents events;
    private final String[] origins;

    public VideoSocketConfig(VideoEvents events,
            @Value("${easyjob.websocket.allowed-origins:http://localhost:3000,http://127.0.0.1:3000}") String[] origins) {
        this.events = events;
        this.origins = origins;
    }

    @Override public void registerWebSocketHandlers(WebSocketHandlerRegistry registry) {
        registry.addHandler(events,"/ws/video/{id}").setAllowedOrigins(origins);
    }

    @Bean
    ThreadPoolTaskExecutor videoEventExecutor() {
        var pool = new ThreadPoolTaskExecutor();
        pool.setCorePoolSize(2);
        pool.setMaxPoolSize(4);
        pool.setQueueCapacity(512);
        pool.setThreadNamePrefix("video-events-");
        pool.setRejectedExecutionHandler(new java.util.concurrent.ThreadPoolExecutor.CallerRunsPolicy());
        return pool;
    }

    @Bean
    RedisMessageListenerContainer videoRedisListeners(RedisConnectionFactory factory) {
        var container = new RedisMessageListenerContainer();
        container.setConnectionFactory(factory);
        container.setTaskExecutor(videoEventExecutor());
        container.addMessageListener(events,new ChannelTopic(VideoEvents.TOPIC));
        return container;
    }
}
