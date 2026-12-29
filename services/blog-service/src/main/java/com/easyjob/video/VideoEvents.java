package com.easyjob.video;

import com.easyjob.exception.BusinessException;
import com.fasterxml.jackson.databind.ObjectMapper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.data.redis.connection.Message;
import org.springframework.data.redis.connection.MessageListener;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.web.socket.*;
import org.springframework.web.socket.handler.ConcurrentWebSocketSessionDecorator;
import org.springframework.web.socket.handler.TextWebSocketHandler;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.Semaphore;

@Component
@RequiredArgsConstructor
@Slf4j
public class VideoEvents extends TextWebSocketHandler implements MessageListener {
    static final String TOPIC = "easyjob:video:events:v1";
    private static final DefaultRedisScript<Long> LIMIT = new DefaultRedisScript<>("""
            local n=redis.call('INCR',KEYS[1])
            if n==1 then redis.call('EXPIRE',KEYS[1],60) end
            return n
            """, Long.class);
    private final JdbcTemplate db;
    private final StringRedisTemplate redis;
    private final ObjectMapper json;
    private final Map<String,Map<String,WebSocketSession>> rooms = new ConcurrentHashMap<>();
    private final Semaphore capacity = new Semaphore(2000);

    void limit(long uid,String action,int max) {
        Long count;
        try {
            count = redis.execute(LIMIT,List.of("easyjob:video:limit:"+action+":"+uid));
        } catch (org.springframework.dao.DataAccessException e) {
            throw new BusinessException(503,"互动服务暂时不可用");
        }
        if (count == null || count > max) throw new BusinessException(429,"操作过于频繁，请稍后再试");
    }

    void changed(String video,String type,long id) {
        TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
            @Override public void afterCommit() {
                String event = video + ":" + type + ":" + id;
                try {
                    redis.convertAndSend(TOPIC,event);
                } catch (RuntimeException ex) {
                    log.warn("Video event relay unavailable, refreshing local viewers");
                    try { deliver(event); } catch (Exception ignored) { /* REST is authoritative. */ }
                }
            }
        });
    }

    @Override public void onMessage(Message message,byte[] pattern) {
        try {
            deliver(new String(message.getBody(), StandardCharsets.UTF_8));
        } catch (Exception e) {
            log.warn("Video event delivery failed: {}",e.getClass().getSimpleName());
        }
    }

    private void deliver(String event) throws IOException {
        String[] parts = event.split(":",3);
        if (parts.length != 3) return;
        var room = rooms.get(parts[0]);
        if (room == null) return;
        var frame = new LinkedHashMap<String,Object>();
        frame.put("type",parts[1]);
        frame.put("videoId",parts[0]);
        frame.put("id",parts[2]);
        if ("danmaku.add".equals(parts[1])) {
            // Recheck publication and deletion on each node. No profile or comment text in Redis.
            var rows = db.queryForList("""
                    SELECT CAST(p.user_id AS CHAR) AS userId,p.body AS text,p.at_ms AS atMs,p.color
                    FROM video_post p JOIN video_interaction_source v ON v.id=p.video_id
                    WHERE p.video_id=? AND p.id=? AND p.kind='danmaku' AND p.removed=0
                    """,parts[0],Long.parseLong(parts[2]));
            if (rows.isEmpty()) return;
            frame.putAll(rows.getFirst());
        } else if (!Set.of("danmaku.remove","comments.changed").contains(parts[1])) return;
        TextMessage outgoing = new TextMessage(json.writeValueAsString(frame));
        room.values().forEach(s -> send(s,outgoing));
    }

    private boolean visible(String video) {
        return !db.queryForList("SELECT id FROM video_interaction_source WHERE id=?",video).isEmpty();
    }

    @Override public void afterConnectionEstablished(WebSocketSession session) throws IOException {
        String path = Objects.requireNonNull(session.getUri()).getPath();
        String video = path.substring(path.lastIndexOf('/')+1);
        if (!video.matches("[0-9a-f]{32}") || !visible(video)) {
            session.close(CloseStatus.POLICY_VIOLATION);
            return;
        }
        if (!capacity.tryAcquire()) {
            session.close(CloseStatus.SERVICE_OVERLOAD);
            return;
        }
        var client = new ConcurrentWebSocketSessionDecorator(session,5000,65536);
        session.getAttributes().put("video",video);
        rooms.compute(video,(key,room) -> {
            if (room == null) room = new ConcurrentHashMap<>();
            room.put(session.getId(),client);
            return room;
        });
        send(client,new TextMessage(json.writeValueAsString(Map.of("type","ready","videoId",video))));
    }

    @Override protected void handleTextMessage(WebSocketSession session,TextMessage message) throws IOException {
        session.close(CloseStatus.POLICY_VIOLATION);
    }

    @Override public void afterConnectionClosed(WebSocketSession session,CloseStatus status) {
        String video = (String)session.getAttributes().remove("video");
        if (video != null) rooms.computeIfPresent(video,(key,room) -> {
            if (room.remove(session.getId()) != null) capacity.release();
            return room.isEmpty() ? null : room;
        });
    }

    private void send(WebSocketSession s, WebSocketMessage<?> frame) {
        try {
            if (s.isOpen()) s.sendMessage(frame);
            else afterConnectionClosed(s,CloseStatus.NORMAL);
        } catch (Exception ex) { drop(s,CloseStatus.SESSION_NOT_RELIABLE); }
    }

    private void drop(WebSocketSession s,CloseStatus status) {
        afterConnectionClosed(s,status);
        try { s.close(status); } catch (IOException ignored) {}
    }

    @Scheduled(fixedDelay=30000)
    public void heartbeat() {
        if (rooms.isEmpty()) return;
        var ids = List.copyOf(rooms.keySet());
        if (ids.isEmpty()) return;
        var live = new HashSet<>(db.queryForList("SELECT id FROM video_interaction_source WHERE id IN (" +
                String.join(",",Collections.nCopies(ids.size(),"?")) + ")",String.class,ids.toArray()));
        for (String id : ids) {
            var room = rooms.get(id);
            if (room == null) continue;
            if (live.contains(id)) room.values().forEach(s -> send(s,new PingMessage()));
            else room.values().forEach(s -> drop(s,CloseStatus.POLICY_VIOLATION));
        }
    }
}
