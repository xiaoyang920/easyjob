package com.easyjob.config;



import com.alibaba.fastjson2.JSON;
import com.alibaba.fastjson2.JSONException;
import com.alibaba.fastjson2.JSONObject;
import com.easyjob.component.RedisComponent;
import com.easyjob.config.CommunityRealtimeRelay.Participant;
import com.easyjob.dto.UserInfo;
import com.easyjob.exception.BusinessException;
import com.easyjob.mapper.ArticleMapper;
import com.easyjob.security.SocketCredentials;
import com.easyjob.service.ArticleAccessService;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Component;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.SubProtocolCapable;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketSession;
import org.springframework.web.socket.handler.TextWebSocketHandler;

import java.io.IOException;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArraySet;
import com.easyjob.security.IdentityTokens.Principal;

@Component
@Slf4j
public class ArticleWebSocketHandler extends TextWebSocketHandler implements SubProtocolCapable {
    private static final int MAX_PAYLOAD_LENGTH = 8192;
    private static final int MAX_CHAT_LENGTH = 500;

    @Autowired
    private RedisComponent redisComponent;
    @Autowired
    private ArticleMapper articles;
    @Autowired
    private ArticleAccessService access;
    @Autowired
    private CommunityRealtimeRelay relay;
    
    private static final Map<String, Set<WebSocketSession>> ARTICLE_SESSIONS = new ConcurrentHashMap<>();
    private static final Map<WebSocketSession, UserInfo> SESSIONS = new ConcurrentHashMap<>();

    @Override
    public List<String> getSubProtocols() {
        return List.of(SocketCredentials.PROTOCOL);
    }

    public void disconnectUser(Long id) {
        SESSIONS.forEach((session,user)->{
            if(id.toString().equals(user.getUserId())) try {session.close(CloseStatus.POLICY_VIOLATION);}
            catch(IOException e){log.warn("Cannot close revoked article session for {}",id,e);}
        });
    }

    /**
     * 连接建立成功
     * @param session
     * @throws Exception
     */
    @Override
    public void afterConnectionEstablished(WebSocketSession session) throws Exception {
        Principal identity=(com.easyjob.security.IdentityTokens.Principal)session.getAttributes().get("authPrincipal");
        session.getAttributes().put("authRegistration",com.easyjob.security.ConnectionSessions.register(identity,()->{try{session.close(CloseStatus.POLICY_VIOLATION);}catch(IOException ignored){}}));
        // 获取用户ID
        UserInfo userInfo = getUserInfo(session);
        if (userInfo!= null) {
            SESSIONS.put(session,userInfo);
            log.info("用户" + userInfo.getUserId() + " 已连接文章，当前在线人数: " + SESSIONS.size());
        }
    }
    /**
     * 接收到消息
     * @param session
     * @param message
     * @throws Exception
     */
    @Override
    protected void handleTextMessage(WebSocketSession session, TextMessage message) throws Exception {
        if (message.getPayloadLength() > MAX_PAYLOAD_LENGTH) {
            session.close(CloseStatus.TOO_BIG_TO_PROCESS);
            return;
        }
        JSONObject msg;
        try {
            msg = JSON.parseObject(message.getPayload());
        } catch (JSONException invalid) {
            session.close(CloseStatus.BAD_DATA);
            return;
        }
        if (msg == null || !(msg.get("type") instanceof String type)) return;
        UserInfo userInfo = SESSIONS.get(session);
        if (userInfo == null) return;

        if ("ping".equals(type)) {
            String room = userInfo.getCurrentArticleId();
            if (room != null && !canEnter(room, userInfo)) leaveRoom(session, userInfo, room);
            redisComponent.refreshUserSpaceExpire(Long.parseLong(userInfo.getUserId()));
            sendMessageSafe(session, new TextMessage("{\"type\":\"pong\"}"));
            return;
        }
        String articleId = articleId(msg.get("articleId"));
        if (articleId == null) return;
        switch (type) {
            case "join_article" -> handleJoinArticle(session, userInfo, articleId);
            case "leave_article" -> leaveRoom(session, userInfo, articleId);
            case "article_chat_message" -> {
                if (msg.get("content") instanceof String content) handleChatMessage(session, userInfo, articleId, content);
            }
            default -> { }
        }
    }

    private static String articleId(Object value) {
        if (!(value instanceof String || value instanceof Number)) return null;
        try {
            long id = Long.parseLong(value.toString());
            return id > 0 ? Long.toString(id) : null;
        } catch (NumberFormatException invalid) {
            return null;
        }
    }

    private boolean canEnter(String articleId, UserInfo user) {
        try {
            access.requireReadablePublished(articles.selectById(Long.valueOf(articleId)), Long.valueOf(user.getUserId()));
            return true;
        } catch (BusinessException denied) {
            return false;
        }
    }
    /**
     * 处理聊天信息
     * @param session
     * @param msg
     */
    private void handleChatMessage(WebSocketSession session, UserInfo userInfo, String articleId, String content) {
        if (content.isBlank() || content.length() > MAX_CHAT_LENGTH || !articleId.equals(userInfo.getCurrentArticleId())) return;
        if (!canEnter(articleId, userInfo)) {
            leaveRoom(session, userInfo, articleId);
            return;
        }
        //构建消息
        Map<String, Object> messageData = new HashMap<>();
        messageData.put("type", "article_chat_message");
        messageData.put("articleId", articleId);
        messageData.put("userId", userInfo.getUserId());
        messageData.put("nickName", userInfo.getNickName());
        messageData.put("avatar", userInfo.getAvatar());
        messageData.put("content", content);
        messageData.put("timestamp", LocalDateTime.now().format(DateTimeFormatter.ISO_LOCAL_DATE_TIME));
        //广播消息
        String payload = JSON.toJSONString(messageData);
        broadcastToArticle(articleId, payload);
        if (relay != null) relay.sendArticleMessage(articleId, payload);
    }
    /**
     * 处理异常
     * @param session
     * @param exception
     * @throws Exception
     */
    @Override
    public void handleTransportError(WebSocketSession session, Throwable exception) throws Exception {
        cleanupSession(session);
    }
    /**
     * 连接关闭
     * @param session
     * @param status
     * @throws Exception
     */
    @Override
    public void afterConnectionClosed(WebSocketSession session, CloseStatus status) throws Exception {
        cleanupSession(session);
    }


    /**
     * 离开文章
     * @param session
     * @param msg
     */
    private void leaveRoom(WebSocketSession session, UserInfo user, String articleId) {
        synchronized (user) {
            if (!articleId.equals(user.getCurrentArticleId())) return;
            user.setCurrentArticleId(null);
            removeSessionFromArticle(session, articleId);
        }
        broadcastUsersUpdate(articleId);
    }


    private void handleJoinArticle(WebSocketSession session, UserInfo user, String articleId) {
        if (!canEnter(articleId, user)) return;
        String previous;
        synchronized (user) {
            if (SESSIONS.get(session) != user) return;
            previous = user.getCurrentArticleId();
            if (previous != null && !articleId.equals(previous)) removeSessionFromArticle(session, previous);
            ARTICLE_SESSIONS.compute(articleId, (id, members) -> {
                Set<WebSocketSession> room = members == null ? new CopyOnWriteArraySet<>() : members;
                room.add(session);
                return room;
            });
            user.setCurrentArticleId(articleId);
        }
        if (previous != null && !articleId.equals(previous)) broadcastUsersUpdate(previous);
        broadcastUsersUpdate(articleId);
    }
    /**
     * 清理session
     * @param session
     */
    private void cleanupSession(WebSocketSession session) {
        try{Object r=session.getAttributes().get("authRegistration");if(r instanceof AutoCloseable registration)registration.close();}catch(Exception ignored){}
        //移除用户会话
        UserInfo userInfo = SESSIONS.remove(session);
        if (userInfo == null) return;
        String articleId;
        synchronized (userInfo) {
            articleId = userInfo.getCurrentArticleId();
            userInfo.setCurrentArticleId(null);
            if (articleId != null) removeSessionFromArticle(session, articleId);
        }
        if (articleId != null) broadcastUsersUpdate(articleId);
    }
    /**
     * 广播文章消息
     * @param articleId
     * @param jsonString
     */
    void broadcastToArticle(String articleId, String jsonString) {
        Set<WebSocketSession> sessions = ARTICLE_SESSIONS.get(articleId);
        if(sessions== null){
            return;
        }
        TextMessage textMessage = new TextMessage(jsonString);
        sessions.forEach(s -> sendMessageSafe(s, textMessage));
    }
    /**
     * 移除用户会话
     * @param session
     * @param articleId
     */
    private void removeSessionFromArticle(WebSocketSession session, String articleId) {
        ARTICLE_SESSIONS.computeIfPresent(articleId, (id, sessions) -> {
            sessions.remove(session);
            return sessions.isEmpty() ? null : sessions;
        });
    }
    /**
     * 广播更新文章在线用户表
     * @param articleId
     */
    private List<Participant> localParticipants(String articleId) {
        Set<WebSocketSession> sessions = ARTICLE_SESSIONS.get(articleId);
        if (sessions == null) return List.of();
        Map<String, Participant> members = new HashMap<>();
        for (WebSocketSession session : sessions) {
            UserInfo user = SESSIONS.get(session);
            if (user != null) members.putIfAbsent(user.getUserId(),
                    new Participant(user.getUserId(), user.getNickName(), user.getAvatar()));
        }
        return members.values().stream().sorted(Comparator.comparing(Participant::userId)).toList();
    }

    private void broadcastUsersUpdate(String articleId) {
        if (relay != null) relay.updatePresence(articleId, () -> localParticipants(articleId));
        refreshPresence(articleId);
    }

    void renewPresence() {
        if (relay == null) return;
        ARTICLE_SESSIONS.keySet().forEach(articleId -> {
            if (relay.updatePresence(articleId, () -> localParticipants(articleId))) refreshPresence(articleId);
        });
    }

    void refreshPresence(String articleId) {
        if (!ARTICLE_SESSIONS.containsKey(articleId)) return;
        Map<String, Participant> members = new HashMap<>();
        for (Participant participant : localParticipants(articleId)) members.put(participant.userId(), participant);
        if (relay != null) {
            for (Participant participant : relay.remoteParticipants(articleId))
                members.putIfAbsent(participant.userId(), participant);
        }
        broadcastToArticle(articleId, JSON.toJSONString(Map.of(
                "type", "article_users_update", "articleId", articleId, "users", members.values())));
    }

    private void sendMessageSafe(WebSocketSession session, TextMessage message) {
        try {
            WebSocketWrites.send(session, message);
        } catch (IOException e) {
            log.error("发送文章 WebSocket 消息失败", e);
        }
    }

    private UserInfo getUserInfo(WebSocketSession session) {
        Object o = session.getAttributes().get("userInfo");
        return o == null ? null : (UserInfo) o;
    }

}
