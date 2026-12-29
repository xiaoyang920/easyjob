package com.easyjob.collab;

import com.easyjob.exception.BusinessException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.data.redis.connection.*;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.data.redis.listener.*;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;
import java.util.function.Consumer;
import org.springframework.jdbc.core.JdbcTemplate;

/** Fixed or leased membership for the internal pilot. Redis carries metadata only, never steps or HTML. */
@Component
@ConditionalOnProperty(name={"easyjob.collab.enabled","easyjob.collab.cluster-enabled"},havingValue="true")
final class DraftCluster implements MessageListener {
    private static final Logger log=LoggerFactory.getLogger(DraftCluster.class);
    private static final ObjectMapper JSON=new ObjectMapper();
    private static final DefaultRedisScript<Long> RELEASE=new DefaultRedisScript<>("""
            if redis.call('get', KEYS[1]) == ARGV[1] then
              redis.call('del', KEYS[1])
              redis.call('publish', ARGV[2], ARGV[3])
              return 1
            end
            return 0
            """,Long.class);
    private final StringRedisTemplate redis;
    private final DraftSocket socket;
    private final DraftDrain drain;
    private final String node,topic;
    private final Set<String> nodes;
    private final DraftMembership membership;
    private final DraftQueue queue;
    private final DraftBroadcast changes;
    private final DraftBroadcast positions;
    private final ScheduledExecutorService heartbeat=Executors.newSingleThreadScheduledExecutor(
            Thread.ofPlatform().daemon().name("draft-lease").factory());
    private final ConcurrentMap<String,Vote> requests=new ConcurrentHashMap<>();

    DraftCluster(StringRedisTemplate redis, DraftCollabStore store,DraftSocket socket,JdbcTemplate db,
                 @Value("${easyjob.collab.dynamic-membership:false}") boolean dynamic,
                 @Value("${easyjob.collab.document-queue:false}") boolean ordered,
                 @Value("${easyjob.collab.node:blog}") String node,
                 @Value("${easyjob.collab.nodes:}") String roster,
                 @Value("${easyjob.collab.topic:easyjob:collab:v1}") String topic) {
        this.redis=redis;
        this.socket=socket;
        this.drain=store.drain;
        this.node=node;
        this.topic=topic;
        this.nodes=dynamic?Set.of():Set.of(roster.split(",",-1));
        if (topic.isBlank() || !node.matches("[a-zA-Z0-9_-]{1,64}") ||
                (dynamic ? !roster.isBlank() : !nodes.contains(node)) ||
                nodes.stream().anyMatch(n->!n.matches("[a-zA-Z0-9_-]{1,64}")))
            throw new IllegalArgumentException("Invalid collaboration node roster or topic");
        membership=dynamic?new DraftMembership(db,node,socket::retire):null;
        changes=new DraftBroadcast("draft-changes-out",256,frame->publish(topic,frame));
        positions=new DraftBroadcast("draft-cursors-out",256,frame->publish(topic+":cursor",frame));
        if (ordered && !dynamic) throw new IllegalArgumentException("Document queue requires leased membership");
        store.cluster=this;
        queue=ordered ? new DraftQueue(db,store,membership,(room,version)->{
            socket.wake(room,null,version);
            changed(room,version);
        }) : null;
        store.queue=queue;
    }

    @org.springframework.context.event.EventListener(org.springframework.boot.context.event.ApplicationReadyEvent.class)
    void register() {
        if (membership==null) return;
        membership.heartbeat();
        if (queue!=null) queue.start();
        int interval=queue==null ? 3 : 1;
        heartbeat.scheduleWithFixedDelay(membership::heartbeat,interval,interval,TimeUnit.SECONDS);
    }

    String identity() {
        return membership==null ? node : membership.current();
    }

    void checkWrite(String bound) {
        if (membership!=null) membership.checkWrite(bound);
    }

    // Blocking prepare waits must never occupy the workers needed for votes or release.
    private final ExecutorService control=Executors.newThreadPerTaskExecutor(
            Thread.ofVirtual().name("draft-control-",0).factory());
    private final ThreadPoolExecutor cursors=new ThreadPoolExecutor(1,1,0,TimeUnit.SECONDS,
            new ArrayBlockingQueue<>(256),Thread.ofPlatform().name("draft-cursors-",0).factory(),
            new ThreadPoolExecutor.DiscardOldestPolicy());

    @jakarta.annotation.PreDestroy
    void shutdown() {
        if (queue!=null) queue.close();
        heartbeat.shutdownNow();
        if (membership!=null) membership.retire();
        changes.close();
        positions.close();
        cursors.shutdownNow();
        control.shutdownNow();
    }

    @Bean RedisMessageListenerContainer draftCursorListeners(RedisConnectionFactory factory) {
        var listener=new RedisMessageListenerContainer();
        listener.setConnectionFactory(factory);
        listener.setSubscriptionExecutor(control);
        listener.setTaskExecutor(cursors);
        listener.addMessageListener((message,pattern)->dispatch(message,true),new ChannelTopic(topic+":cursor"));
        return listener;
    }

    @Bean RedisMessageListenerContainer draftListeners(RedisConnectionFactory factory) {
        var listener=new RedisMessageListenerContainer();
        listener.setConnectionFactory(factory);
        listener.setTaskExecutor(control);
        listener.addMessageListener(this,new ChannelTopic(topic));
        return listener;
    }

    @Scheduled(fixedDelay=6000)
    void expireCursors() { socket.expireCursors(); }

    private String key(String room) { return topic+":drain:"+room; }

    void checkAttach(String room) {
        // A restarted process has lost its local freeze. Do not admit tabs during a lease.
        if (!Boolean.FALSE.equals(redis.hasKey(key(room)))) throw new DraftDrain.Busy();
    }

    private ObjectNode event(String kind,String room) {
        return event(kind,room,identity());
    }

    private ObjectNode event(String kind,String room,String sender) {
        return JSON.createObjectNode().put("kind",kind).put("room",room).put("node",sender)
                .put("leased",membership!=null);
    }

    private void publish(String channel,String frame) {
        try { redis.convertAndSend(channel,frame); }
        catch (RuntimeException unavailable) {
            // Missed wake-ups are recovered by the periodic authenticated pull.
            log.debug("Draft relay unavailable");
        }
    }

    void comments(String room) {
        try { changes.offer("comments/"+room,event("comments",room).toString()); }
        catch (DraftDrain.Busy retired) { /* Already committed. */ }
    }

    void changed(String room) {
        changed(room,-1);
    }

    private void changed(String room,long version) {
        // Access changes must never be coalesced away by a versioned wake.
        try {
            var message=event("changed",room);
            if (version>=0) message.put("version",version);
            changes.offer(version<0 ? room : "commit/"+room,message.toString());
        }
        catch (DraftDrain.Busy retired) { /* Already committed. Peers also poll. */ }
    }

    void cursor(String room,String tab,String user,long version,int anchor,int head) {
        positions.offer(tab,event("cursor",room).put("tab",tab).put("user",user)
                .put("version",version).put("anchor",anchor).put("head",head).toString());
    }

    private static BusinessException conflict() {
        return new BusinessException(409,"协作节点或编辑端未全部确认，请检查连接和本地修改后重试");
    }

    // Count each node in the captured roster once, including nodes with no local editors.
    static final class Vote {
        final String room;
        private final Set<String> missing;
        private final Set<Long> present=new HashSet<>();
        private boolean failed;
        Vote(String room,Set<String> nodes) { this.room=room; missing=new HashSet<>(nodes); }
        synchronized void reply(String sender,boolean ok,Set<Long> writers) {
            if (!missing.remove(sender)) return;
            failed |= !ok;
            present.addAll(writers);
            notifyAll();
        }
        synchronized void await(long deadline,Set<Long> required) throws InterruptedException {
            while (!failed && !missing.isEmpty()) {
                long remaining=deadline-System.nanoTime();
                if (remaining<=0) throw conflict();
                TimeUnit.NANOSECONDS.timedWait(this,remaining);
            }
            if (failed || required.isEmpty() || !present.equals(required)) throw conflict();
        }
    }

    private Set<String> roster(boolean lock) {
        return membership==null ? nodes : membership.roster(lock);
    }

    void run(String room,Set<Long> writers,long version,String hash,boolean closeOnSuccess,Consumer<Runnable> commit) {
        String nonce=UUID.randomUUID().toString();
        boolean closed=false;
        long start=System.nanoTime();
        long deadline=start+TimeUnit.SECONDS.toNanos(6);
        // Leave margin before remote nodes auto-resume after a lost release.
        long commitDeadline=start+TimeUnit.SECONDS.toNanos(10);
        final String coordinator;
        try {
            coordinator=identity();
            if (!Boolean.TRUE.equals(redis.opsForValue().setIfAbsent(key(room),nonce,Duration.ofSeconds(20))))
                throw conflict();
        } catch (org.springframework.dao.DataAccessException | DraftDrain.Busy unavailable) { throw conflict(); }
        try {
            // Capture after admission is closed. Subscribers may include observers.
            final Set<String> expected;
            try {
                expected=roster(false);
                if (!expected.contains(coordinator)) throw conflict();
                var vote=new Vote(room,expected);
                requests.put(nonce,vote);
                var prepare=event("prepare",room,coordinator).put("nonce",nonce).put("version",version).put("hash",hash);
                prepare.putPOJO("writers",writers);
                Long receivers=redis.convertAndSend(topic,prepare.toString());
                if (membership==null && (receivers==null || receivers!=expected.size()))
                    throw conflict();
                vote.await(deadline,writers);
                if (!nonce.equals(redis.opsForValue().get(key(room))) || System.nanoTime()>=deadline) throw conflict();
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
                throw conflict();
            } catch (org.springframework.dao.DataAccessException unavailable) { throw conflict(); }

            commit.accept(()->{
                if (!expected.equals(roster(true)) || !coordinator.equals(identity()) ||
                        System.nanoTime()>=commitDeadline) throw conflict();
            });
            closed=closeOnSuccess;
        } catch (DraftDrain.Busy retired) {
            throw conflict();
        } finally {
            requests.remove(nonce);
            var release=event(closed?"closed":"resume",room,coordinator).put("nonce",nonce);
            try { redis.execute(RELEASE,List.of(key(room)),nonce,topic,release.toString()); }
            catch (RuntimeException unavailable) { log.warn("Draft release missed, waiting for expiry"); }
            drain.release(room,nonce,closed);
        }
    }

    private void prepare(String room,String nonce,JsonNode frame) {
        if (!nonce.equals(redis.opsForValue().get(key(room)))) return;
        String voter=identity();
        if (membership!=null) {
            var active=roster(false);
            if (!active.contains(voter) || !active.contains(frame.path("node").asText())) return;
        }
        var response=event("vote",room,voter).put("nonce",nonce);
        try {
            var writers=writers(frame);
            var present=drain.prepare(room,nonce,writers,frame.path("version").asLong(),frame.path("hash").asText());
            response.put("ok",true).putPOJO("writers",present);
            // A coordinator crash or lost release must never strand the editor.
            CompletableFuture.delayedExecutor(12,TimeUnit.SECONDS).execute(()->drain.release(room,nonce,false));
            if (!nonce.equals(redis.opsForValue().get(key(room)))) {
                drain.release(room,nonce,false);
                return;
            }
        } catch (RuntimeException failed) {
            response.put("ok",false);
        }
        publish(topic,response.toString());
    }

    private static Set<Long> writers(JsonNode frame) {
        var result=new HashSet<Long>();
        frame.path("writers").forEach(id->result.add(id.longValue()));
        return result;
    }

    @Override public void onMessage(Message message,byte[] pattern) {
        dispatch(message,false);
    }

    private void dispatch(Message message,boolean cursorChannel) {
        try {
            var frame=JSON.readTree(message.getBody());
            String sender=frame.path("node").asText(), kind=frame.path("kind").asText();
            if (frame.path("leased").asBoolean(false)!=(membership!=null) || cursorChannel!="cursor".equals(kind)) return;
            if (membership==null && !nodes.contains(sender)) return;
            if (membership!=null) DraftCollabStore.uuid(frame.path("node"));
            String room=DraftCollabStore.uuid(frame.path("room"));
            if ("comments".equals(kind)) {
                if(!identity().equals(sender)) socket.comments(room,false);
                return;
            }
            if ("changed".equals(kind)) {
                if (!identity().equals(sender)) {
                    long version=frame.path("version").asLong(-1);
                    if (queue!=null) queue.checkCompletions();
                    socket.wake(room,null,version);
                }
                return;
            }
            if ("cursor".equals(kind)) {
                if (!identity().equals(sender)) socket.remoteCursor(sender+":"+frame.path("tab").asText(),room,
                        frame.path("user").asText(),frame.path("version").asLong(-1),
                        frame.path("anchor").asInt(-1),frame.path("head").asInt(-1));
                return;
            }
            String nonce=DraftCollabStore.uuid(frame.path("nonce"));
            switch (kind) {
                case "prepare" -> prepare(room,nonce,frame);
                case "vote" -> {
                    var vote=requests.get(nonce);
                    if (vote!=null && vote.room.equals(room)) vote.reply(sender,frame.path("ok").asBoolean(),writers(frame));
                }
                case "closed","resume" -> drain.release(room,nonce,"closed".equals(kind));
                default -> { }
            }
        } catch (Exception malformed) { log.warn("Ignored invalid or unavailable collaboration relay frame"); }
    }
}
