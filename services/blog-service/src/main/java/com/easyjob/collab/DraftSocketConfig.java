package com.easyjob.collab;

import com.easyjob.config.ChatHandshakeInterceptor;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Configuration;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.socket.config.annotation.WebSocketConfigurer;
import org.springframework.web.socket.config.annotation.WebSocketHandlerRegistry;

@Configuration
@ConditionalOnProperty(name="easyjob.collab.enabled",havingValue="true")
public class DraftSocketConfig implements WebSocketConfigurer {
    private final DraftCollabStore store;
    private final DraftSocket socket;
    @org.springframework.context.annotation.Bean DraftCollabStore collabStore(){return store;}
    @org.springframework.context.annotation.Bean DraftSocket draftSocket(){return socket;}
    private final ChatHandshakeInterceptor auth;
    private final String[] origins;
    public DraftSocketConfig(JdbcTemplate db, PlatformTransactionManager manager, ChatHandshakeInterceptor auth,
            @Value("${easyjob.collab.engine-port:3197}") int port,
            @Value("${easyjob.collab.pilot-users:}") String pilotUsers,
            @Value("${easyjob.collab.room-guests:}") String roomGuests,
            @Value("${COLLAB_ENGINE_SECRET}") String secret,
            @Value("${easyjob.websocket.allowed-origins:http://127.0.0.1:3000}") String[] origins) {
        store=new DraftCollabStore(db,new TransactionTemplate(manager),port,secret,new DraftPilot(pilotUsers,roomGuests));
        socket=new DraftSocket(store);
        this.auth=auth;
        this.origins=origins;
    }
    @Override public void registerWebSocketHandlers(WebSocketHandlerRegistry registry) {
        registry.addHandler(socket,"/ws/draft").addInterceptors(auth).setAllowedOrigins(origins);
    }
}
