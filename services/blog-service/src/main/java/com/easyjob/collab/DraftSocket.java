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
    record Wake(String skip,long version) {
        Wake merge(Wake next) {
            return new Wake(skip.equals(next.skip) ? skip : "",
                    version<0 || next.version<0 ? -1 : Math.max(version,next.version));
        }
        boolean needed(String connection,long delivered) {
            return !connection.equals(skip) && (version<0 || delivered<version);
        }
    }
    private final ConcurrentHashMap<String,Wake> pendingWake=new ConcurrentHashMap<>();
    private final ObjectMapper json=new ObjectMapper();
    private final ConcurrentHashMap<String, WebSocketSession> peers=new ConcurrentHashMap<>();

    public DraftSocket(DraftCollabStore store) {this.store=store;}
    @Override public List<String> getSubProtocols() {return List.of(SocketCredentials.PROTOCOL);}

    @Override public void afterConnectionEstablished(WebSocketSession session) throws Exception {
        var p=(Principal)session.getAttributes().get("authPrincipal");
        if (p==null || p.anonymous() || !store.pilot.mayConnect(Long.parseLong(p.userId()))) {
            session.close(CloseStatus.POLICY_VIOLATION);
            return;
        }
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
            DraftCluster cluster=store.cluster;
            String instance=cluster==null ? null : cluster.identity();
            if (instance!=null && !instance.equals(attrs.computeIfAbsent("draftInstance",ignored->instance)))
                throw new DraftDrain.Busy();
            var req=json.readTree(message.asBytes());
            String id=DraftCollabStore.uuid(req.path("session"));
            if (!id.equals(attrs.getOrDefault("room",id))) throw new DraftCollabStore.Denied();
            var identity=(Principal)attrs.get("authPrincipal");
            if (!store.pilot.eligibleFor(Long.parseLong(identity.userId()),id)) throw new DraftCollabStore.Denied();
            if ("drain_ack".equals(req.path("type").asText())) {
                if (!id.equals(attrs.get("room"))) throw new DraftCollabStore.Denied();
                store.drain.acknowledge(id,session.getId(),req);
                return;
            }
            if ("presence".equals(req.path("type").asText())) {
                if(!id.equals(attrs.get("room")))throw new DraftCollabStore.Denied();
                int anchor=req.path("anchor").asInt(-1), head=req.path("head").asInt(-1);
                long now=System.nanoTime();
                Cursor last=cursors.get(session.getId());
                if(last!=null && now-last.seen<750_000_000L)return;
                var members=new java.util.HashMap<String,DraftCollabStore.Participant>();
                for (var member:store.participants(id,Long.parseLong(identity.userId())))
                    members.put(member.user(),member);
                long version=req.path("version").asLong(-1);
                cursors.put(session.getId(),new Cursor(id,identity.userId(),version,anchor,head,now));
                if (store.cluster!=null) store.cluster.cursor(id,session.getId(),identity.userId(),version,anchor,head);
                var response=json.createObjectNode().put("type","presence");
                var list=response.putArray("peers");
                for (Cursor cursor:cursors.values()) {
                    if (!cursor.session.equals(id) || cursor.user.equals(identity.userId()) || now-cursor.seen>6_000_000_000L)continue;
                    var m=members.get(cursor.user);
                    if (m!=null) list.addObject().put("user",m.user()).put("name",m.name()).put("version",cursor.version)
                            .put("anchor",cursor.anchor).put("head",cursor.head);
                }
                connection.sendMessage(new TextMessage(response.toString()));
                return;
            }
            long user=Long.parseLong(identity.userId());
            if (!attrs.containsKey("room") && !"pull".equals(req.path("type").asText()))
                throw new DraftCollabStore.Denied();
            if (!attrs.containsKey("room")) {
                // Authenticate before joining a drain. Read the actual head after admission,
                // so a completed restore cannot leave a new tab on the old snapshot.
                store.checkAccess(id,user);
                if (cluster!=null) cluster.checkAttach(id);
                store.drain.attach(session.getId(),new DraftDrain.Tab(id,user,
                        body -> connection.sendMessage(new TextMessage(body))));
                attrs.put("room",id);
                attrs.put("draftComments",req.path("comments").asBoolean(false));
                if (!connection.isOpen()) {
                    store.drain.detach(session.getId());
                    return;
                }
            }
            var result=store.handle(user,req,session.getId(),instance);
            if (cluster!=null && !instance.equals(cluster.identity())) throw new DraftDrain.Busy();
            connection.sendMessage(new TextMessage(result.message()));
            // A partial tail already tells the client to pull up to this head.
            attrs.put("draftDelivered",result.head());
            if (result.changed()) {
                wake(id,connection);
                if (store.cluster!=null) store.cluster.changed(id);
            }
        } catch (DraftDrain.Busy busy) {
            session.close(CloseStatus.SERVICE_OVERLOAD);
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

    void retire(String instance) {
        for (var peer:peers.values()) {
            if (!instance.equals(peer.getAttributes().get("draftInstance"))) continue;
            store.drain.detach(peer.getId());
            try { peer.close(CloseStatus.SERVICE_RESTARTED); }
            catch (Exception ignored) { /* The next frame will also check the bound instance. */ }
        }
    }

    void remoteCursor(String key,String room,String user,long version,int anchor,int head) {
        if (peers.values().stream().anyMatch(p->room.equals(p.getAttributes().get("room"))))
            cursors.put(key,new Cursor(room,user,version,anchor,head,System.nanoTime()));
    }

    void expireCursors() {
        long now=System.nanoTime();
        cursors.values().removeIf(c->now-c.seen>6_000_000_000L);
    }

    void comments(String room,boolean relay) {
        if(relay && store.cluster!=null) store.cluster.comments(room);
        for(var peer:peers.values()) {
            if(!room.equals(peer.getAttributes().get("room")) ||
                    !Boolean.TRUE.equals(peer.getAttributes().get("draftComments"))) continue;
            try { peer.sendMessage(new TextMessage("{\"type\":\"comments\"}")); }
            catch(Exception ignored) { /* Reopening the panel also reloads discussions. */ }
        }
    }

    void refresh(String id) {
        notifyRoom(id,new Wake("",-1));
        if (store.cluster!=null) store.cluster.changed(id);
    }

    // No document data in notifications. Every pull authenticates against MySQL.
    void wake(String id,WebSocketSession except) { wake(id,except,-1); }

    void wake(String id,WebSocketSession except,long version) {
        // One leading window per room. Do not extend it on every keystroke.
        // If two writers commit, notify both, even if one was the first sender.
        Wake wake=new Wake(except==null ? "" : except.getId(),version);
        pendingWake.compute(id,(room,previous)->{
            if (previous!=null) return previous.merge(wake);
            java.util.concurrent.CompletableFuture.delayedExecutor(25,java.util.concurrent.TimeUnit.MILLISECONDS,
                    Thread::startVirtualThread).execute(()->notifyRoom(room,pendingWake.remove(room)));
            return wake;
        });
    }

    private void notifyRoom(String id,Wake wake) {
        for (var peer:peers.values()) {
            if (!id.equals(peer.getAttributes().get("room")) ||
                    !wake.needed(peer.getId(),(long)peer.getAttributes().getOrDefault("draftDelivered",-1L))) continue;
            try {peer.sendMessage(new TextMessage("{\"type\":\"changed\"}"));}
            catch(Exception ignored) { /* clients poll for missed notifications */ }
        }
    }

    @Override public void afterConnectionClosed(WebSocketSession session,CloseStatus status) throws Exception {
        store.drain.detach(session.getId());
        peers.remove(session.getId());
        cursors.remove(session.getId());
        if (session.getAttributes().remove("authRegistration") instanceof AutoCloseable cleanup) cleanup.close();
    }
}
