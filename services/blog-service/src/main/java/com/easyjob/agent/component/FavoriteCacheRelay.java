package com.easyjob.agent.component;

import com.easyjob.mapper.UserActionMapper;
import com.easyjob.mapper.UserActionMapper.Change;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import lombok.extern.slf4j.Slf4j;
import org.springframework.amqp.core.Queue;
import org.springframework.amqp.core.QueueBuilder;
import org.springframework.amqp.rabbit.connection.CorrelationData;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.context.annotation.Bean;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
@Slf4j
public class FavoriteCacheRelay {
    static final String QUEUE = "easyjob.agent.favorites.changed.v1";
    private final UserActionMapper store;
    private final RabbitTemplate rabbit;

    public FavoriteCacheRelay(UserActionMapper store, RabbitTemplate rabbit) {
        this.store = store;
        this.rabbit = rabbit;
        rabbit.setMandatory(true);
    }

    @Bean
    public Queue favoriteInvalidationQueue() {
        return QueueBuilder.durable(QUEUE).build();
    }

    @Scheduled(fixedDelayString = "${agent.favorite-cache.relay-ms:1000}")
    public void relay() {
        try {
            for (Change event : store.pendingFavorites()) {
                if (store.claimFavorites(event) != 1) continue;
                CorrelationData confirmation = new CorrelationData(UUID.randomUUID().toString());
                rabbit.convertAndSend("", QUEUE, Map.of("userId", event.userId(), "revision", event.revision()),
                        message -> {
                            // An offline Agent cannot have any live pages after two cache lifetimes.
                            message.getMessageProperties().setExpiration("600000");
                            return message;
                        }, confirmation);
                if (!confirmation.getFuture().get(5, TimeUnit.SECONDS).isAck() || confirmation.getReturned() != null)
                    throw new IllegalStateException("Favorites invalidation was not routed");
                // An old acknowledgement must never clear a later commit.
                store.confirmFavorites(event);
            }
        } catch (Exception error) {
            if (error instanceof InterruptedException) Thread.currentThread().interrupt();
            log.warn("收藏缓存失效消息未投递，保留待重试记录: {}", error.getClass().getSimpleName());
        }
    }
}
