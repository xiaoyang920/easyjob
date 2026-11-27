package com.easyjob.config;

import org.junit.jupiter.api.Test;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketSession;

import java.io.IOException;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeoutException;

import static java.util.concurrent.TimeUnit.MILLISECONDS;
import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class WebSocketWritesTests {
    @Test
    void serializesSendsPerSessionWithoutBlockingAnotherSession() throws Exception {
        var firstSession = openSession();
        var secondSession = openSession();
        var firstMessage = new TextMessage("first");
        var queuedMessage = new TextMessage("queued");
        var otherMessage = new TextMessage("other");
        var sending = new CountDownLatch(1);
        var allowSendToFinish = new CountDownLatch(1);
        var queued = new CountDownLatch(1);
        doAnswer(invocation -> {
            sending.countDown();
            assertTrue(allowSendToFinish.await(5, SECONDS));
            return null;
        }).when(firstSession).sendMessage(firstMessage);

        try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
            var first = executor.submit(() -> {
                WebSocketWrites.send(firstSession, firstMessage);
                return null;
            });
            try {
                assertTrue(sending.await(5, SECONDS));
                var next = executor.submit(() -> {
                    queued.countDown();
                    WebSocketWrites.send(firstSession, queuedMessage);
                    return null;
                });
                assertTrue(queued.await(5, SECONDS));
                executor.submit(() -> {
                    WebSocketWrites.send(secondSession, otherMessage);
                    return null;
                }).get(5, SECONDS);
                assertThrows(TimeoutException.class, () -> next.get(100, MILLISECONDS));
                allowSendToFinish.countDown();
                next.get(5, SECONDS);
                first.get(5, SECONDS);
            } finally {
                allowSendToFinish.countDown();
            }
        }
        verify(firstSession).sendMessage(queuedMessage);
        verify(secondSession).sendMessage(otherMessage);
    }

    @Test
    void releasesSendLockAfterFailure() throws Exception {
        var session = openSession();
        var failed = new TextMessage("failed");
        var next = new TextMessage("next");
        doThrow(new IOException("transport failed")).when(session).sendMessage(failed);

        assertThrows(IOException.class, () -> WebSocketWrites.send(session, failed));
        var send = new FutureTask<Void>(() -> {
            WebSocketWrites.send(session, next);
            return null;
        });
        Thread.startVirtualThread(send);
        send.get(5, SECONDS);
        verify(session).sendMessage(next);
    }

    private WebSocketSession openSession() {
        var session = mock(WebSocketSession.class);
        when(session.isOpen()).thenReturn(true);
        when(session.getAttributes()).thenReturn(new ConcurrentHashMap<>());
        return session;
    }
}
