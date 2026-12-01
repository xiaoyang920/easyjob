package com.easyjob.config;

import com.alibaba.fastjson2.JSON;
import com.alibaba.fastjson2.JSONObject;
import com.easyjob.dto.NotificationMessage;
import com.easyjob.service.impl.SseEmitterService;
import jakarta.annotation.PreDestroy;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.context.annotation.Bean;
import org.springframework.data.redis.connection.Message;
import org.springframework.data.redis.connection.MessageListener;
import org.springframework.data.redis.connection.RedisConnectionFactory;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.data.redis.listener.ChannelTopic;
import org.springframework.data.redis.listener.RedisMessageListenerContainer;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Supplier;
import java.util.stream.IntStream;

@Component
@Slf4j
public class CommunityRealtimeRelay implements MessageListener {
    private static final String TOPIC = "easyjob:community:events:v1";
    private static final Duration PRESENCE_TTL = Duration.ofSeconds(70);
    private static final DefaultRedisScript<Long> WRITE_PRESENCE = new DefaultRedisScript<>("""
            redis.replicate_commands()
            local time = redis.call('TIME')
            local now = time[1] * 1000 + math.floor(time[2] / 1000)
            local changed = redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now) > 0
            if ARGV[2] == '' then
              local removed = redis.call('ZREM', KEYS[1], ARGV[1])
              local deleted = redis.call('DEL', KEYS[2])
              changed = removed > 0 or deleted > 0 or changed
            else
              local previous = redis.call('GET', KEYS[2])
              if previous == ARGV[2] then
                redis.call('PEXPIRE', KEYS[2], ARGV[3])
              else
                redis.call('SET', KEYS[2], ARGV[2], 'PX', ARGV[3])
              end
              local added = redis.call('ZADD', KEYS[1], now + tonumber(ARGV[3]), ARGV[1])
              redis.call('PEXPIRE', KEYS[1], ARGV[4])
              changed = previous ~= ARGV[2] or added > 0 or changed
            end
            if not changed then return 0 end
            redis.call('PUBLISH', ARGV[5], ARGV[6])
            return 1
            """, Long.class);
    private final String node = UUID.randomUUID().toString();
    private final StringRedisTemplate redis;
    private final ObjectProvider<ArticleWebSocketHandler> rooms;
    private final SseEmitterService notifications;
    private final Object[] roomLocks = IntStream.range(0, 64).mapToObj(i -> new Object()).toArray();
    private final Set<String> publishedRooms = ConcurrentHashMap.newKeySet();
    private volatile boolean closing;

    public record Participant(String userId, String nickName, String avatar) {}

    public CommunityRealtimeRelay(StringRedisTemplate redis, ObjectProvider<ArticleWebSocketHandler> rooms,
                                  SseEmitterService notifications) {
        this.redis = redis;
        this.rooms = rooms;
        this.notifications = notifications;
    }

    @Bean
    RedisMessageListenerContainer communityRedisListeners(RedisConnectionFactory factory) {
        RedisMessageListenerContainer container = new RedisMessageListenerContainer();
        container.setConnectionFactory(factory);
        container.addMessageListener(this, new ChannelTopic(TOPIC));
        return container;
    }

    public void notifyUser(NotificationMessage notification) {
        notifications.sendToUser(notification.getUserId(), notification);
        publish("notification", notification.getUserId().toString(), JSON.toJSONString(notification));
    }

    void sendArticleMessage(String room, String payload) {
        publish("article_chat", room, payload);
    }

    boolean updatePresence(String room, Supplier<List<Participant>> participants) {
        synchronized (roomLock(room)) {
            if (closing) return false;
            return writePresence(room, participants.get());
        }
    }

    private boolean writePresence(String room, List<Participant> local) {
        try {
            String index = presenceKey(room), snapshot = index + ':' + node;
            if (!local.isEmpty()) publishedRooms.add(room);
            Long changed = redis.execute(WRITE_PRESENCE, List.of(index, snapshot), node,
                    local.isEmpty() ? "" : JSON.toJSONString(local), Long.toString(PRESENCE_TTL.toMillis()),
                    Long.toString(PRESENCE_TTL.plusSeconds(60).toMillis()), TOPIC,
                    envelope("article_presence", room, ""));
            if (local.isEmpty()) publishedRooms.remove(room);
            return Long.valueOf(1).equals(changed);
        } catch (RuntimeException unavailable) {
            log.warn("Article presence synchronization unavailable");
            return false;
        }
    }

    private Object roomLock(String room) {
        return roomLocks[Math.floorMod(room.hashCode(), roomLocks.length)];
    }

    @PreDestroy
    void close() {
        closing = true;
        // Wait for any writes that started before shutdown before draining the tracked rooms.
        for (Object lock : roomLocks) {
            synchronized (lock) {
                publishedRooms.stream().filter(room -> roomLock(room) == lock).toList()
                        .forEach(room -> writePresence(room, List.of()));
            }
        }
    }

    List<Participant> remoteParticipants(String room) {
        try {
            String index = presenceKey(room);
            Set<String> members = redis.opsForZSet().rangeByScore(index, System.currentTimeMillis(), Double.POSITIVE_INFINITY);
            if (members == null || members.isEmpty()) return List.of();
            List<String> snapshots = members.stream().filter(member -> !node.equals(member))
                    .map(member -> index + ':' + member).toList();
            if (snapshots.isEmpty()) return List.of();
            List<String> values = redis.opsForValue().multiGet(snapshots);
            return values == null ? List.of() : values.stream().filter(value -> value != null)
                    .flatMap(value -> JSON.parseArray(value, Participant.class).stream()).toList();
        } catch (RuntimeException unavailable) {
            log.debug("Unable to read remote article presence", unavailable);
            return List.of();
        }
    }

    @Scheduled(fixedDelay = 20000)
    void renewPresence() {
        rooms.getObject().renewPresence();
    }

    private static String presenceKey(String room) {
        return TOPIC + ":presence:" + room;
    }

    private void publish(String kind, String target, String payload) {
        try {
            redis.convertAndSend(TOPIC, envelope(kind, target, payload));
        } catch (RuntimeException unavailable) {
            log.warn("Community realtime relay unavailable: kind={}", kind);
        }
    }

    private String envelope(String kind, String target, String payload) {
        return JSON.toJSONString(Map.of("node", node, "kind", kind, "target", target, "payload", payload));
    }

    @Override
    public void onMessage(Message message, byte[] pattern) {
        try {
            JSONObject envelope = JSON.parseObject(message.getBody());
            if (node.equals(envelope.getString("node"))) return;
            String target = envelope.getString("target");
            String payload = envelope.getString("payload");
            switch (envelope.getString("kind")) {
                case "notification" -> notifications.sendToUser(Long.valueOf(target),
                        JSON.parseObject(payload, NotificationMessage.class));
                case "article_chat" -> rooms.getObject().broadcastToArticle(target, payload);
                case "article_presence" -> rooms.getObject().refreshPresence(target);
                default -> { }
            }
        } catch (RuntimeException invalid) {
            log.warn("Ignored invalid community realtime frame");
        }
    }
}
