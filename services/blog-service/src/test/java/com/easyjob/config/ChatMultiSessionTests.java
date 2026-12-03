package com.easyjob.config;
import org.junit.jupiter.api.*;
import org.springframework.web.socket.*;
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import com.alibaba.fastjson2.JSONObject;
import java.util.ArrayList;
import org.springframework.web.socket.WebSocketSession;

class ChatMultiSessionTests {
    ChatWebSocketHandler handler=new ChatWebSocketHandler();List<WebSocketSession> sockets=new ArrayList<>();
    WebSocketSession socket(long uid, String sid) throws Exception {
        WebSocketSession session = mock(WebSocketSession.class);
        Map<String, Object> attributes = new HashMap<>(Map.of("userId", uid, "authSessionId", sid));
        when(session.getAttributes()).thenReturn(attributes);
        when(session.isOpen()).thenReturn(true);
        sockets.add(session);
        handler.afterConnectionEstablished(session);
        return session;
    }
    @AfterEach void close(){for(WebSocketSession s:sockets)handler.afterConnectionClosed(s,CloseStatus.NORMAL);ChatWebSocketHandler.relay=null;ChatWebSocketHandler.revokeRelay=null;ChatWebSocketHandler.presenceAudience=null;ChatWebSocketHandler.presenceRecipients=null;}
    @Test void allTabsReceiveAndClosingOneTabKeepsAnotherOnline()throws Exception{
        WebSocketSession a=socket(7,"device-a");WebSocketSession b=socket(7,"device-b");clearInvocations(a,b);
        ChatWebSocketHandler.sendToUser(7L,"message");verify(a).sendMessage(argThat(m->m.getPayload().equals("message")));verify(b).sendMessage(argThat(m->m.getPayload().equals("message")));
        handler.afterConnectionClosed(a,CloseStatus.NORMAL);assertTrue(ChatWebSocketHandler.isOnline(7L));clearInvocations(b);
        ChatWebSocketHandler.sendToUser(7L,"next");verify(b).sendMessage(argThat(m->m.getPayload().equals("next")));
    }
    @Test void revokingOneDeviceClosesOnlyMatchingSockets()throws Exception{
        WebSocketSession a=socket(7,"device-a");WebSocketSession b=socket(7,"device-b");WebSocketSession other=socket(8,"device-a");
        ChatWebSocketHandler.disconnectSession(7L,"device-a");verify(a).close(CloseStatus.POLICY_VIOLATION);verify(b,never()).close(any());verify(other,never()).close(any());
    }
    @Test void localDeliveryPublishesExactlyOneCrossNodeEnvelope()throws Exception{
        socket(7,"a");socket(7,"b");ArrayList<String> frames=new ArrayList<String>();ChatWebSocketHandler.relay=(uid,data)->frames.add(uid+":"+data);
        ChatWebSocketHandler.sendToUser(7L,"hello");assertEquals(List.of("7:hello"),frames);
    }
    @Test void presenceUsesOneRecipientLookupAndReachesOnlyMatchingLocalTabs() throws Exception {
        ChatWebSocketHandler.presenceAudience = uid -> uid == 7 ? Set.of(8L) : Set.of();
        WebSocketSession subject = socket(8, "friend");
        WebSocketSession stranger = socket(9, "stranger");
        WebSocketSession first = socket(7, "viewer-a");
        WebSocketSession second = socket(7, "viewer-b");
        verify(first).sendMessage(argThat(message -> {
            JSONObject frame = com.alibaba.fastjson2.JSON.parseObject(message.getPayload().toString());
            return "online_users".equals(frame.getString("type")) && frame.getJSONArray("userIds").equals(List.of("8"));
        }));

        List<Long> lookups = new ArrayList<>();
        ChatWebSocketHandler.presenceAudience = uid -> fail("Broadcast must not look up each viewer");
        ChatWebSocketHandler.presenceRecipients = uid -> {
            lookups.add(uid);
            return Set.of(7L, 20L);
        };
        clearInvocations(subject, stranger, first, second);

        ChatWebSocketHandler.presenceLocal(8L, true);
        ChatWebSocketHandler.presenceLocal(8L, false);

        assertEquals(List.of(8L, 8L), lookups);
        for (WebSocketSession viewer : List.of(first, second)) {
            verify(viewer).sendMessage(argThat(message -> presenceEvent(message, "online")));
            verify(viewer).sendMessage(argThat(message -> presenceEvent(message, "offline")));
        }
        verify(subject, never()).sendMessage(any());
        verify(stranger, never()).sendMessage(any());

        ChatWebSocketHandler.presenceRecipients = uid -> { throw new IllegalStateException("Database unavailable"); };
        clearInvocations(first, second);
        ChatWebSocketHandler.presenceLocal(8L, true);
        verify(first, never()).sendMessage(any());
        verify(second, never()).sendMessage(any());
    }

    private static boolean presenceEvent(WebSocketMessage<?> message, String type) {
        JSONObject frame = com.alibaba.fastjson2.JSON.parseObject(message.getPayload().toString());
        return type.equals(frame.getString("type")) && "8".equals(frame.getString("userId"));
    }
}
