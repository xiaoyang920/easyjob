package com.easyjob.collab;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.github.benmanes.caffeine.cache.Cache;
import com.github.benmanes.caffeine.cache.Caffeine;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.support.GeneratedKeyHolder;

import java.sql.Statement;
import java.util.*;
import java.util.concurrent.*;
import java.util.function.ObjLongConsumer;

import static com.easyjob.collab.DraftCollabStore.*;

/**
 * Short-lived cross-node inbox. A ticket is never an acknowledgement. Only
 * a committed log entry can advance a client, including after a leader change.
 */
final class DraftQueue implements AutoCloseable {
    private static final Logger log=LoggerFactory.getLogger(DraftQueue.class);
    private static final ObjectMapper JSON=new ObjectMapper();
    private final JdbcTemplate db;
    private final DraftCollabStore store;
    private final DraftMembership membership;
    private final ObjLongConsumer<String> changed;
    private final ScheduledExecutorService ticker=Executors.newSingleThreadScheduledExecutor(
            Thread.ofPlatform().daemon().name("draft-inbox").factory());
    private final ExecutorService workers=Executors.newVirtualThreadPerTaskExecutor();
    private final Set<String> working=ConcurrentHashMap.newKeySet();
    private final Map<Long,CompletableFuture<Boolean>> waiting=new ConcurrentHashMap<>();
    private final Semaphore capacity=new Semaphore(256);
    private static final int TTL_SECONDS=7;
    private static final int SINGLE_WAIT_MS=30, BURST_MIN_MS=100, QUIET_MS=45, BURST_MAX_MS=220;

    // Short-lived sizing hint only. Never wait indefinitely for missing writers.
    private final Cache<String,Integer> recentBurst=Caffeine.newBuilder()
            .maximumSize(1024).expireAfterWrite(5,TimeUnit.SECONDS).build();

    static boolean due(int count,int previous,long oldestMs,long quietMs) {
        if (count>=64 || oldestMs>=BURST_MAX_MS) return true;
        if (oldestMs<SINGLE_WAIT_MS) return false;
        if (previous>=8) {
            if (count>=previous) return true;
            // A busy room may have just one of many tickets visible on the
            // first scan. Avoid committing it while peers are still arriving.
            return oldestMs>=BURST_MIN_MS && quietMs>=2*QUIET_MS;
        }
        return count<8 || (oldestMs>=BURST_MIN_MS && quietMs>=QUIET_MS);
    }

    private record Wave(String room,int count,long oldestMs,long quietMs) {}
    private final java.util.concurrent.atomic.AtomicBoolean completionDue=new java.util.concurrent.atomic.AtomicBoolean();
    private long nextScan, nextCompletion;

    // A notification is just a hint. Check the actual durable head/permissions
    // in SQL. A missed publication must not strand an in-flight ticket.
    void checkCompletions() { completionDue.set(true); }

    DraftQueue(JdbcTemplate db,DraftCollabStore store,DraftMembership membership,ObjLongConsumer<String> changed) {
        this.db=db;
        this.store=store;
        this.membership=membership;
        this.changed=changed;
    }

    // Rendezvous hashing uses process lease IDs, never deployment names.
    static String leader(String room,Set<String> live) {
        return live.stream().max(Comparator.comparing(id->hash(room+"/"+id))).orElseThrow(DraftDrain.Busy::new);
    }

    void start() {
        ticker.scheduleWithFixedDelay(this::tick,20,20,TimeUnit.MILLISECONDS);
        ticker.scheduleWithFixedDelay(()->{
            try { db.update("DELETE FROM article_collab_inbox WHERE expires_at<=UTC_TIMESTAMP(3) LIMIT 512"); }
            catch (RuntimeException e) { log.debug("Inbox cleanup delayed"); }
        },5,5,TimeUnit.SECONDS);
    }

    @Override public void close() {
        ticker.shutdownNow();
        workers.shutdownNow();
        waiting.values().forEach(f->f.completeExceptionally(new DraftDrain.Busy()));
    }

    void submit(String room,String source,long user,String client,String op,long base,String steps,boolean map)
            throws Exception {
        if (!membership.current().equals(source) || !capacity.tryAcquire()) throw new DraftDrain.Busy();
        try {
            var keys=new GeneratedKeyHolder();
            db.update(con->{
                var ps=con.prepareStatement("""
                        INSERT INTO article_collab_inbox(session_id,source_id,user_id,client_id,op_id,
                             base_version,steps_json,allow_map,expires_at)
                        VALUES(?,?,?,?,?,?,?,?,TIMESTAMPADD(SECOND,?,UTC_TIMESTAMP(3)))
                        """,Statement.RETURN_GENERATED_KEYS);
                ps.setString(1,room);
                ps.setString(2,source);
                ps.setLong(3,user);
                ps.setString(4,client);
                ps.setString(5,op);
                ps.setLong(6,base);
                ps.setString(7,steps);
                ps.setBoolean(8,map);
                ps.setInt(9,TTL_SECONDS);
                return ps;
            },keys);
            long ticket=Objects.requireNonNull(keys.getKey()).longValue();
            var done=new CompletableFuture<Boolean>();
            waiting.put(ticket,done);
            try {
                if (!done.get(8,TimeUnit.SECONDS)) throw new Invalid();
            } finally {
                waiting.remove(ticket);
                // Normal completion already removed these tickets together.
                if (!done.isDone() || done.isCompletedExceptionally())
                    db.update("DELETE FROM article_collab_inbox WHERE ticket=?",ticket);
            }
        } finally {
            capacity.release();
        }
    }

    private void releaseCompleted(String me) {
        // Limit the delete to tickets observed by this JVM's waiters. A new
        // insert can become visible before submit() registers its future.
        var completed=new LinkedHashMap<Long,Boolean>();
        db.query("""
                SELECT q.ticket,q.rejected FROM article_collab_inbox q
                JOIN article_collab_session s ON s.session_id=q.session_id
                LEFT JOIN article_collab_member m ON m.session_id=q.session_id AND m.user_id=q.user_id
                WHERE q.source_id=? AND (q.rejected OR q.base_version<s.head_version OR s.state<>'ACTIVE'
                    OR m.user_id IS NULL OR m.revoked_at IS NOT NULL OR m.member_role='VIEWER')
                """,r->{
            long ticket=r.getLong(1);
            if (waiting.containsKey(ticket)) completed.put(ticket,!r.getBoolean(2));
        },me);
        if (completed.isEmpty()) return;
        var ids=completed.keySet().toArray();
        db.update("DELETE FROM article_collab_inbox WHERE ticket IN ("
                +String.join(",",Collections.nCopies(ids.length,"?"))+")",ids);
        completed.forEach((id,ok)->{
            var future=waiting.get(id);
            if (future!=null) future.complete(ok);
        });
    }

    // One completion poll per source JVM, independent of local WebSocket count.
    private void tick() {
        try {
            String me=membership.current();
            boolean active=!waiting.isEmpty();
            if (active && (completionDue.getAndSet(false) || System.nanoTime()-nextCompletion>=0)) {
                nextCompletion=System.nanoTime()+TimeUnit.MILLISECONDS.toNanos(200);
                releaseCompleted(me);
            }
            long now=System.nanoTime();
            if (!active && now-nextScan<0) return;
            nextScan=now+TimeUnit.MILLISECONDS.toNanos(150);
            // Let a wave that is still growing settle, but never extend its
            // deadline beyond the oldest ticket's budget.
            var rooms=db.query("""
                    SELECT q.session_id,COUNT(*),
                           TIMESTAMPDIFF(MICROSECOND,MIN(q.expires_at),UTC_TIMESTAMP(3)),
                           TIMESTAMPDIFF(MICROSECOND,MAX(q.expires_at),UTC_TIMESTAMP(3))
                    FROM article_collab_inbox q
                    JOIN article_collab_session s ON s.session_id=q.session_id AND s.head_version=q.base_version
                    WHERE s.state='ACTIVE' AND q.rejected=FALSE AND q.expires_at>UTC_TIMESTAMP(3)
                    GROUP BY q.session_id ORDER BY MIN(q.expires_at),q.session_id
                    """,(r,i)->new Wave(r.getString(1),r.getInt(2),
                    TTL_SECONDS*1000+r.getLong(3)/1000,TTL_SECONDS*1000+r.getLong(4)/1000))
                    .stream().filter(w->due(w.count,Objects.requireNonNullElse(recentBurst.getIfPresent(w.room),0),
                            w.oldestMs,w.quietMs)).map(Wave::room).toList();
            if (rooms.isEmpty()) return;
            var eligible=membership.processors(false).eligible();
            for (String room:rooms) {
                if (working.size()>=16) break;
                if (me.equals(leader(room,eligible)) && working.add(room))
                    workers.execute(()->{
                        try { process(room,me); }
                        catch (DraftDrain.Busy | Denied e) { /* retry against the new roster */ }
                        catch (Exception e) { log.warn("Deferred draft queue ({})",e.getClass().getSimpleName()); }
                        finally { working.remove(room); }
                    });
            }
        } catch (RuntimeException e) {
            log.debug("Draft queue scan delayed ({})",e.getClass().getSimpleName());
        }
    }

    private record Item(long ticket,String source,long user,String client,String op,long base,String steps,boolean map) {}
    private record Applied(Item item,long base,long end,String steps,String hash) {}

    private void process(String room,String me) throws Exception {
        var items=db.query("""
                SELECT q.ticket,q.source_id,q.user_id,q.client_id,q.op_id,q.base_version,q.steps_json,q.allow_map
                FROM article_collab_inbox q
                JOIN article_collab_session s ON s.session_id=q.session_id AND s.head_version=q.base_version
                JOIN article_collab_node n ON n.instance_id=q.source_id AND n.expires_at>UTC_TIMESTAMP(3)
                JOIN article_collab_member m ON m.session_id=q.session_id AND m.user_id=q.user_id
                WHERE q.session_id=? AND q.rejected=FALSE AND q.expires_at>UTC_TIMESTAMP(3)
                AND m.revoked_at IS NULL AND m.member_role IN ('EDITOR','OWNER')
                ORDER BY q.ticket LIMIT 64
                """,(r,i)->new Item(r.getLong(1),r.getString(2),r.getLong(3),r.getString(4),
                r.getString(5),r.getLong(6),r.getString(7),r.getBoolean(8)),room);
        if (items.isEmpty()) return;
        var first=items.getFirst();
        Head h=store.head(room,first.user,false);
        if (h.version()!=first.base) return;
        String original=store.documents.load(room,h.version(),h.seq(),h.hash());
        var input=JSON.createArrayNode();
        int bytes=0;
        for (var item:items) {
            bytes+=item.steps.getBytes(java.nio.charset.StandardCharsets.UTF_8).length;
            if (bytes>256*1024 || !store.pilot.eligibleFor(item.user,room)) break;
            input.addObject().put("allowMap",item.map).set("steps",JSON.readTree(item.steps));
            if (!item.map) break;
        }
        if (input.isEmpty()) return;
        JsonNode result;
        try {
            result=store.engine("order",JSON.writeValueAsBytes(Map.of(
                    "doc",JSON.readTree(original),"version",SCHEMA,"batches",input)));
        } catch (Invalid e) {
            db.update("UPDATE article_collab_inbox SET rejected=TRUE WHERE ticket=?",first.ticket);
            checkCompletions();
            return;
        }
        var accepted=result.required("accepted");
        if (!accepted.isArray() || accepted.isEmpty() || accepted.size()>input.size()) throw new Invalid();
        List<Applied> writes=new ArrayList<>();
        long version=h.version();
        for (var output:accepted) {
            var item=items.get(writes.size());
            var steps=output.required("steps");
            if (!steps.isArray() || steps.size()!=input.get(writes.size()).get("steps").size()) throw new Invalid();
            long end=Math.addExact(version,steps.size());
            writes.add(new Applied(item,version,end,JSON.writeValueAsString(steps),output.required("hash").asText()));
            version=end;
        }
        String doc=result.required("doc").textValue();
        var last=writes.getLast();
        if (!hash(doc).equals(last.hash)) throw new Invalid();
        boolean committed=Boolean.TRUE.equals(store.tx.execute(status->commit(room,me,h,writes,doc)));
        if (committed) {
            store.documents.remember(room,last.end,h.seq()+writes.size(),last.hash,doc);
            for (var w:writes) {
                var item=w.item;
                store.rememberCommit(room,w.base,w.end,item.user,item.client,item.op,w.steps,w.hash);
            }
            if (writes.size()>=8) recentBurst.put(room,writes.size());
            checkCompletions();
            changed.accept(room,last.end);
        }
    }

    // No network validation under the session lock. Both sender leases and
    // the elected processor are fenced again here, along with all tickets.
    private boolean commit(String room,String me,Head h,List<Applied> writes,String doc) {
        Head current=store.head(room,writes.getFirst().item.user,true);
        if (current.version()!=h.version() || !current.hash().equals(h.hash())) return false;
        store.requireWriter(current);
        var writers=new HashSet<>(db.queryForList("""
                SELECT user_id FROM article_collab_member WHERE session_id=? AND revoked_at IS NULL
                AND member_role IN ('OWNER','EDITOR') FOR UPDATE
                """,Long.class,room));
        var processors=membership.processors(true);
        if (!me.equals(leader(room,processors.eligible())) || !me.equals(membership.current())) return false;
        for (var write:writes)
            if (!writers.contains(write.item.user) || !processors.live().contains(write.item.source)) return false;
        var ids=writes.stream().mapToLong(w->w.item.ticket).boxed().toArray();
        var tickets=db.queryForList("SELECT ticket FROM article_collab_inbox WHERE expires_at>UTC_TIMESTAMP(3)"
                +" AND rejected=FALSE AND ticket IN ("+String.join(",",Collections.nCopies(ids.length,"?"))
                +") FOR UPDATE",Long.class,ids);
        if (tickets.size()!=writes.size()) return false;
        store.drain.checkQueued(room);
        db.batchUpdate("""
                INSERT INTO article_collab_op(session_id,batch_seq,base_version,version,user_id,client_id,
                    op_id,request_hash,steps_json,doc_hash,submitted_hash,processor_id)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                """,new org.springframework.jdbc.core.BatchPreparedStatementSetter() {
            public int getBatchSize() { return writes.size(); }
            public void setValues(java.sql.PreparedStatement ps,int i) throws java.sql.SQLException {
                var w=writes.get(i);
                var item=w.item;
                ps.setString(1,room);
                ps.setLong(2,h.seq()+i+1);
                ps.setLong(3,w.base);
                ps.setLong(4,w.end);
                ps.setLong(5,item.user);
                ps.setString(6,item.client);
                ps.setString(7,item.op);
                ps.setString(8,hash(w.base+"\n"+w.steps));
                ps.setString(9,w.steps);
                ps.setString(10,w.hash);
                ps.setString(11,hash(item.base+"\n"+item.steps));
                ps.setString(12,me);
            }
        });
        var last=writes.getLast();
        store.documents.advance(room,last.end,h.seq()+writes.size(),h.checkpoint(),last.hash,doc,false);
        // A long batch must not commit through a locally expired process lease.
        membership.checkWrite(me);
        return true;
    }
}
