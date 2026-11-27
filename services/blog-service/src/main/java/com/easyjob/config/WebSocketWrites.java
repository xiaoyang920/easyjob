package com.easyjob.config;

import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketSession;

import java.io.IOException;
import java.util.concurrent.locks.ReentrantLock;

final class WebSocketWrites {
    private static final String SEND_LOCK_ATTRIBUTE = WebSocketWrites.class.getName() + ".sendLock";

    private WebSocketWrites() {}

    static void send(WebSocketSession session, TextMessage message) throws IOException {
        if (!session.isOpen()) {
            return;
        }
        // Spring's session attributes are concurrent and live with the connection.
        ReentrantLock sendLock = (ReentrantLock) session.getAttributes()
                .computeIfAbsent(SEND_LOCK_ATTRIBUTE, key -> new ReentrantLock());
        sendLock.lock();
        try {
            if (session.isOpen()) {
                session.sendMessage(message);
            }
        } finally {
            sendLock.unlock();
        }
    }
}
