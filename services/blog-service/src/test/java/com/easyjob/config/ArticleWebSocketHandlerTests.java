package com.easyjob.config;

import com.easyjob.dto.UserInfo;
import com.easyjob.entity.Article;
import com.easyjob.mapper.ArticleMapper;
import com.easyjob.service.ArticleAccessService;
import org.junit.jupiter.api.Test;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketSession;

import java.util.concurrent.ConcurrentHashMap;

import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.clearInvocations;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class ArticleWebSocketHandlerTests {
    @Test
    void requiresPublishedRoomMembershipAndRemovesThePreviousRoom() throws Exception {
        var articles = mock(ArticleMapper.class);
        var handler = new ArticleWebSocketHandler();
        ReflectionTestUtils.setField(handler, "articles", articles);
        ReflectionTestUtils.setField(handler, "access", new ArticleAccessService(null, null, null, null));
        for (long id : new long[]{1, 2, 3}) {
            var article = new Article();
            article.setStatus(id == 3 ? 0 : 1);
            when(articles.selectById(id)).thenReturn(article);
        }
        var reader = session("7");
        var writer = session("8");
        handler.afterConnectionEstablished(reader);
        handler.afterConnectionEstablished(writer);
        try {
            handler.handleTextMessage(reader, message("join_article", 1L));
            clearInvocations(reader, writer);
            handler.handleTextMessage(writer, message("article_chat_message", 1L));
            handler.handleTextMessage(writer, message("join_article", 3L));
            verify(reader, never()).sendMessage(any());
            verify(writer, never()).sendMessage(any());

            handler.handleTextMessage(writer, message("join_article", 1L));
            handler.handleTextMessage(reader, message("join_article", 2L));
            clearInvocations(reader, writer);
            handler.handleTextMessage(writer, message("article_chat_message", 1L));
            verify(writer).sendMessage(argThat(value -> value.getPayload().toString().contains("article_chat_message")));
            verify(reader, never()).sendMessage(any());
        } finally {
            handler.afterConnectionClosed(reader, CloseStatus.NORMAL);
            handler.afterConnectionClosed(writer, CloseStatus.NORMAL);
        }
    }

    private static WebSocketSession session(String id) {
        var session = mock(WebSocketSession.class);
        var attributes = new ConcurrentHashMap<String, Object>();
        var user = new UserInfo();
        user.setUserId(id);
        attributes.put("userInfo", user);
        when(session.getAttributes()).thenReturn(attributes);
        when(session.isOpen()).thenReturn(true);
        return session;
    }

    private static TextMessage message(String type, long articleId) {
        return new TextMessage("{\"type\":\"" + type + "\",\"articleId\":" + articleId + ",\"content\":\"你好\"}");
    }
}
