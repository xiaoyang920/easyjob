package com.easyjob.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.socket.config.annotation.EnableWebSocket;
import org.springframework.web.socket.config.annotation.WebSocketConfigurer;
import org.springframework.web.socket.config.annotation.WebSocketHandlerRegistry;

@Configuration
@EnableWebSocket
public class WebSocketConfig implements WebSocketConfigurer {
    private final ChatWebSocketHandler chatWebSocketHandler;
    private final ArticleWebSocketHandler articleWebSocketHandler;
    private final ArticleHandshakeInterceptor articleHandshakeInterceptor;
    private final ChatHandshakeInterceptor handshakeInterceptor;
    private final String[] allowedOrigins;

    public WebSocketConfig(ChatWebSocketHandler chatWebSocketHandler, ArticleWebSocketHandler articleWebSocketHandler,
                           ArticleHandshakeInterceptor articleHandshakeInterceptor, ChatHandshakeInterceptor handshakeInterceptor,
                           @Value("${easyjob.websocket.allowed-origins:http://localhost:3000,http://127.0.0.1:3000}")
                           String[] allowedOrigins) {
        this.chatWebSocketHandler = chatWebSocketHandler;
        this.articleWebSocketHandler = articleWebSocketHandler;
        this.articleHandshakeInterceptor = articleHandshakeInterceptor;
        this.handshakeInterceptor = handshakeInterceptor;
        this.allowedOrigins = allowedOrigins.length > 0 ? allowedOrigins
                : new String[]{"http://localhost:3000", "http://127.0.0.1:3000"};
    }

    @Override
    public void registerWebSocketHandlers(WebSocketHandlerRegistry registry) {
        // 聊天Socket
        registry.addHandler(chatWebSocketHandler, "/ws/chat")
                .addInterceptors(handshakeInterceptor)
                .setAllowedOrigins(allowedOrigins);
        // 文章Socket
        registry.addHandler(articleWebSocketHandler, "/ws/article")
                .addInterceptors(articleHandshakeInterceptor)
                .setAllowedOrigins(allowedOrigins);
    }
}
