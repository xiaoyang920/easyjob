package com.easyjob.collab;

import com.easyjob.security.ConnectionSessions;
import com.easyjob.security.IdentityTokens.Principal;
import com.easyjob.security.SocketCredentials;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.web.socket.*;
import org.springframework.web.socket.handler.ConcurrentWebSocketSessionDecorator;
import org.springframework.web.socket.handler.TextWebSocketHandler;

import java.io.IOException;
import java.util.List;
import java.util.concurrent.ConcurrentHashMap;

public final class DraftSocket extends TextWebSocketHandler implements SubProtocolCapable {
    private record Cursor(String session, String user, long version, int anchor, int head, long seen) {}
    private final ConcurrentHashMap<String, Cursor> cursors=new ConcurrentHashMap<>();
    private final DraftCollabStore store;
    private final ObjectMapper json=new ObjectMapper();
    private final ConcurrentHashMap<String, WebSocketSession> peers=new ConcurrentHashMap<>();

    public DraftSocket(DraftCollabStore store) {this.store=store;}
    @Override public List<String> getSubProtocols() {return List.of(SocketCredentials.PROTOCOL);}

    @Override public void afterConnectionEstablished(WebSocketSession session) throws Exception {
        var p=(Principal)session.getAttributes().get("authPrincipal");
        if (p==null || p.anonymous()) {session.close(CloseStatus.POLICY_VIOLATION);return;}
        session.setTextMessageSizeLimit(131072);
        session.getAttributes().put("authRegistration",ConnectionSessions.register(p,()->{
            try {session.close(CloseStatus.POLICY_VIOLATION);} catch(IOException ignored){}
        }));
        peers.put(session.getId(),new ConcurrentWebSocketSessionDecorator(session,5000,2_000_000));
    }

    @Override protected void handleTextMessage(WebSocketSession session, TextMessage message) throws Exception {
        var connection=peers.get(session.getId());
        if (connection==null) return;
        var attrs=session.getAttributes();
        try {
            var req=json.readTree(message.asBytes());
            String id=DraftCollabStore.uuid(req.path("session"));
            if (!id.equals(attrs.getOrDefault("room",id))) throw new DraftCollabStore.Denied();
            var identity=(Principal)attrs.get("authPrincipal");
            if ("presence".equals(req.path("type").asText())) {
                if(!id.equals(attrs.get("room")))throw new DraftCollabStore.Denied();
                int anchor=req.path("anchor").asInt(-1), head=req.path("head").asInt(-1);
                long now=System.nanoTime();
                Cursor last=cursors.get(session.getId());
                if(last!=null && now-last.seen<100_000_000L)return;
                var members=store.participants(id,Long.parseLong(identity.userId()));
                cursors.put(session.getId(),new Cursor(id,identity.userId(),req.path("version").asLong(-1),anchor,head,now));
                var response=json.createObjectNode().put("type","presence");
                var list=response.putArray("peers");
                for (Cursor cursor:cursors.values()) {
                    if (!cursor.session.equals(id) || cursor.user.equals(identity.userId()) || now-cursor.seen>6_000_000_000L)continue;
                    members.stream().filter(m->m.user().equals(cursor.user)).findFirst().ifPresent(m->
                        list.addObject().put("user",m.user()).put("name",m.name()).put("version",cursor.version)
                            .put("anchor",cursor.anchor).put("head",cursor.head));
                }
                connection.sendMessage(new TextMessage(response.toString()));
                return;
            }
            var result=store.handle(Long.parseLong(identity.userId()),req);
            attrs.put("room",id);
            connection.sendMessage(new TextMessage(result.message()));
            if (result.changed()) {
                // Wake-ups never include document data. Each pull rechecks access.
                for (var peer:peers.values()) {
                    if (peer==connection || !id.equals(peer.getAttributes().get("room"))) continue;
                    try {peer.sendMessage(new TextMessage("{\"type\":\"changed\"}"));}
                    catch (Exception ignored) { /* clients poll for missed notifications */ }
                }
            }
        } catch (DraftCollabStore.ReadOnly downgraded) {
            connection.sendMessage(new TextMessage("{\"type\":\"readonly\"}"));
        } catch (DraftCollabStore.Denied denied) {
            session.close(CloseStatus.POLICY_VIOLATION);
        } catch (DraftCollabStore.Invalid | IllegalArgumentException | com.fasterxml.jackson.core.JsonProcessingException invalid) {
            session.close(CloseStatus.BAD_DATA);
        } catch(Exception unavailable) {
            session.close(CloseStatus.SERVER_ERROR);
        }
    }

    void refresh(String id) {
        for (var peer:peers.values()) {
            if (!id.equals(peer.getAttributes().get("room")))continue;
            try {peer.sendMessage(new TextMessage("{\"type\":\"changed\"}"));}
            catch(Exception ignored) { /* clients poll for missed notifications */ }
        }
    }

    @Override public void afterConnectionClosed(WebSocketSession session,CloseStatus status) throws Exception {
        peers.remove(session.getId());
        cursors.remove(session.getId());
        if (session.getAttributes().remove("authRegistration") instanceof AutoCloseable cleanup) cleanup.close();
    }
}
