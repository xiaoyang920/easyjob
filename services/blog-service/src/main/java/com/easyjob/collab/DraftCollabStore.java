package com.easyjob.collab;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.github.benmanes.caffeine.cache.Cache;
import com.github.benmanes.caffeine.cache.Caffeine;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.support.TransactionTemplate;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Duration;
import java.util.HexFormat;
import java.util.Map;
import java.util.UUID;

/** Serializes accepted batches. The revision binding is changed only by the lifecycle service. */
public final class DraftCollabStore {
    public static final int SCHEMA = 3;
    private final JdbcTemplate db;
    final TransactionTemplate tx;
    private final ObjectMapper json = new ObjectMapper();
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
    private final URI engine;
    private final String secret;
    // Accepted batches are immutable. A cache hit still requires a fresh SQL head and role.
    private record Position(String room,long base) {}
    private final ConcurrentHashMap<Position,CountDownLatch> validating=new ConcurrentHashMap<>();
    // Guard only cache fills. SQL authorization always precedes history reads.
    private final java.util.concurrent.locks.ReentrantLock[] fetchLocks =
            java.util.stream.IntStream.range(0,64).mapToObj(i->new java.util.concurrent.locks.ReentrantLock())
                    .toArray(java.util.concurrent.locks.ReentrantLock[]::new);
    private final Cache<Position,ObjectNode> commits=Caffeine.newBuilder()
            .maximumWeight(8*1024*1024)
            .weigher((Position key,ObjectNode batch)->1024+2*batch.path("steps").textValue().length())
            .expireAfterAccess(Duration.ofMinutes(2)).build();

    final DraftPilot pilot;
    final DraftDocuments documents;

    @org.springframework.scheduling.annotation.Scheduled(fixedDelay=1000)
    void flushCheckpoints() { documents.flushDue(); }

    final DraftDrain drain = new DraftDrain();
    volatile DraftCluster cluster;
    volatile DraftQueue queue;

    // Restore, finish and submit all pass the same final guard before SQL commit.
    void coordinate(String room,java.util.Set<Long> writers,long version,String hash,boolean closeOnSuccess,Runnable write) {
        if (cluster==null) {
            drain.run(room,writers,version,hash,closeOnSuccess,()->tx.executeWithoutResult(status->write.run()));
            return;
        }
        cluster.run(room,writers,version,hash,closeOnSuccess,guard->tx.executeWithoutResult(status->{
            write.run();
            guard.run();
        }));
    }

    DraftCollabStore(JdbcTemplate db, TransactionTemplate tx, int port, String secret, DraftPilot pilot) {
        this.pilot = pilot;
        this.documents = new DraftDocuments(db,this);
        this.db = db;
        this.tx = tx;
        this.engine = URI.create("http://127.0.0.1:" + port + "/internal/doc/apply-steps");
        if (secret == null || secret.length() < 32) throw new IllegalArgumentException("Missing engine secret");
        this.secret = secret;
    }

    record Head(long version, long seq, long checkpoint, String hash, String role) {}
    record Result(String message, boolean changed, long head) {}
    static final class Denied extends RuntimeException {}
    static final class ReadOnly extends RuntimeException {}
    static final class Invalid extends RuntimeException {}

    /** Authorize a private AI request without returning the document or holding a write lock. */
    public boolean canAssist(long user, String session, long version, String hash) {
        if (!pilot.includes(user) || version < 0 || !hash.matches("[0-9a-f]{64}")) return false;
        return Boolean.TRUE.equals(db.queryForObject("""
                SELECT EXISTS(SELECT 1 FROM article_collab_session s
                JOIN article_collab_member m ON m.session_id=s.session_id AND m.user_id=s.owner_id
                WHERE s.session_id=? AND s.owner_id=? AND s.state='ACTIVE' AND s.schema_version=?
                AND s.article_id IS NOT NULL AND s.revision_id IS NOT NULL
                AND m.member_role='OWNER' AND m.revoked_at IS NULL
                AND s.head_version=? AND COALESCE(s.head_doc_hash,s.snapshot_doc_hash)=?)
                """, Boolean.class, session, user, SCHEMA, version, hash));
    }

    void checkAccess(String id,long user) { head(id,user,false); }

    Head head(String id, long user, boolean lock) {
        if (!pilot.eligibleFor(user,id)) throw new Denied();
        // For writes keep the session -> member lock order shared by role changes.
        // Ordinary reads see membership and the document head in one statement.
        String role=lock ? "NULL" : "m.member_role";
        String join=lock ? "" : " JOIN article_collab_member m ON m.session_id=s.session_id AND m.user_id=? AND m.revoked_at IS NULL ";
        var heads = db.query("""
                SELECT s.head_version,s.batch_seq,COALESCE(s.snapshot_batch_seq,s.batch_seq),
                       COALESCE(s.head_doc_hash,s.snapshot_doc_hash),s.owner_id,%s
                FROM article_collab_session s %s
                WHERE s.session_id=? AND s.state='ACTIVE' AND s.schema_version=? AND (
                    (s.article_id IS NULL AND s.revision_id IS NULL AND s.revision_lock_version IS NULL)
                    OR (s.article_id IS NOT NULL AND s.revision_id IS NOT NULL AND s.revision_lock_version IS NOT NULL)
                )
                """.formatted(role,join) + (lock ? " FOR UPDATE" : ""),
                (r,i) -> {
                    if (!pilot.includes(r.getLong(5))) throw new Denied();
                    return new Head(r.getLong(1),r.getLong(2),r.getLong(3),r.getString(4),r.getString(6));
                },lock ? new Object[]{id,SCHEMA} : new Object[]{user,id,SCHEMA});
        if (heads.size()!=1) throw new Denied();
        Head h=heads.getFirst();
        if (!lock) return h;
        var roles=db.queryForList("""
                SELECT member_role FROM article_collab_member
                WHERE session_id=? AND user_id=? AND revoked_at IS NULL FOR UPDATE
                """,String.class,id,user);
        if (roles.size()!=1) throw new Denied();
        return new Head(h.version,h.seq,h.checkpoint,h.hash,roles.getFirst());
    }

    static String hash(String data) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(data.getBytes(StandardCharsets.UTF_8)));
        } catch (java.security.NoSuchAlgorithmException impossible) {throw new AssertionError(impossible);}
    }

    static String uuid(JsonNode value) {
        if (!value.isTextual() || !UUID.fromString(value.asText()).toString().equals(value.asText()))
            throw new Invalid();
        return value.asText();
    }

    record Participant(String user,String name,String role) {}
    java.util.List<Participant> participants(String id,long user) {
        if (!pilot.eligibleFor(user,id)) throw new Denied();
        var members=db.query("""
                SELECT m.user_id,u.nick_name,m.member_role
                FROM article_collab_session s JOIN article_collab_member m ON m.session_id=s.session_id
                JOIN user_info u ON u.user_id=m.user_id
                WHERE s.session_id=? AND s.state='ACTIVE' AND s.schema_version=?
                AND m.revoked_at IS NULL AND u.status=1
                """,(r,i)->new Participant(r.getString(1),r.getString(2),r.getString(3)),id,SCHEMA)
                .stream().filter(m -> pilot.eligibleFor(Long.parseLong(m.user),id)).toList();
        if(members.stream().noneMatch(m->m.user.equals(Long.toString(user)))
                || members.stream().noneMatch(m -> "OWNER".equals(m.role)))throw new Denied();
        return members;
    }

    void requireWriter(Head head) {
        if ("VIEWER".equals(head.role)) throw new ReadOnly();
        if (!"EDITOR".equals(head.role) && !"OWNER".equals(head.role)) throw new Denied();
    }

    private List<ObjectNode> batches(String id,long base,long head,int limit) {
        var found=new ArrayList<ObjectNode>(limit);
        long next=base;
        int chars=0;
        while (next<head && found.size()<limit && chars<=256*1024) {
            var batch=commits.getIfPresent(new Position(id,next));
            if (batch==null) {
                var key=new Position(id,next);
                var lock=fetchLocks[Math.floorMod(key.hashCode(),fetchLocks.length)];
                lock.lock();
                try {
                    batch=commits.getIfPresent(key);
                    if (batch==null) {
                        // Bound a cold fetch even if a run of full-document restores is waiting.
                        var rows=db.query("""
                                SELECT user_id,client_id,op_id,base_version,version,steps_json,doc_hash
                                FROM article_collab_op WHERE session_id=? AND base_version>=? AND base_version<?
                                ORDER BY base_version LIMIT ?
                                """,(r,i)->json.createObjectNode().put("author",r.getString(1)).put("client",r.getString(2))
                                .put("op",r.getString(3)).put("base",r.getLong(4)).put("version",r.getLong(5))
                                .put("steps",r.getString(6)).put("hash",r.getString(7)),id,next,head,Math.min(8,limit-found.size()));
                        if (rows.isEmpty()) break;
                        for (var row:rows) commits.put(new Position(id,row.path("base").asLong()),row);
                        batch=rows.getFirst();
                    }
                } finally {
                    lock.unlock();
                }
            }
            found.add(batch);
            chars+=batch.path("steps").textValue().length();
            next=batch.path("version").asLong();
        }
        return found;
    }

    // Keep the first commit wire-compatible. Only opt-in requests can receive a tail.
    private Result read(Head h, String id, long user, long base,int limit) throws Exception {
        var response=json.createObjectNode().put("role",h.role).put("head",h.version)
                .put("user", Long.toString(user)).put("schema",SCHEMA);
        if (base==-1) {
            response.put("type","snapshot").put("doc",documents.load(id,h.version,h.seq,h.hash)).put("hash",h.hash);
        } else if (base==h.version) {
            response.put("type","ready").put("hash",h.hash);
        } else {
            if (base<0 || base>h.version) throw new Invalid();
            var batches=batches(id,base,h.version,limit);
            if (batches.isEmpty()) throw new Invalid();
            long expected=base;
            int bytes=0;
            for (var batch:batches) {
                long end=batch.path("version").asLong();
                if (batch.path("base").asLong()!=expected || end<=expected || end>h.version) throw new Invalid();
                // Never split a single batch (a full-document restore may exceed the tail budget).
                bytes+=json.writeValueAsBytes(batch).length+1;
                if (expected==base) response.put("type","commit").setAll(batch);
                else if (bytes>256*1024 || end-base>256) break;
                else response.withArray("following").add(batch);
                expected=end;
            }
        }
        return new Result(json.writeValueAsString(response),false,h.version);
    }

    private void checkRetry(String id,long user,String client,String op,String requestHash) {
        String fingerprint=queue==null ? "request_hash" : "COALESCE(submitted_hash,request_hash)";
        var rows=db.queryForList("""
                SELECT %s FROM article_collab_op
                WHERE session_id=? AND user_id=? AND client_id=? AND op_id=?
                """.formatted(fingerprint),String.class,id,user,client,op);
        if (!rows.isEmpty() && !rows.getFirst().equals(requestHash)) throw new Invalid();
    }

    JsonNode engine(String action,byte[] payload) throws Exception {
        var call=HttpRequest.newBuilder(engine.resolve(action)).timeout(Duration.ofSeconds(3))
                .header("Authorization","Bearer "+secret).header("Content-Type","application/json")
                .POST(HttpRequest.BodyPublishers.ofByteArray(payload)).build();
        var answer=http.send(call,HttpResponse.BodyHandlers.ofByteArray());
        if (answer.statusCode()>=500) throw new java.io.IOException("Document engine unavailable");
        if (answer.statusCode()!=200) throw new Invalid();
        var checked=json.readTree(answer.body());
        return checked;
    }

    public Result handle(long user, JsonNode request) throws Exception {
        return handle(user,request,null,null);
    }

    Result handle(long user, JsonNode request, String connection,String instance) throws Exception {
        String id=uuid(request.path("session"));
        if (!request.path("base").isIntegralNumber() || !request.path("base").canConvertToLong()
                || !request.path("schema").isInt() || request.path("schema").intValue()!=SCHEMA) throw new Invalid();
        long base=request.get("base").longValue();
        Head h=head(id,user,false);
        int limit=request.path("catchUp").asBoolean(false) ? 8 : 1;
        if (queue!=null && limit==8 && request.path("wideTail").asBoolean(false)) limit=64;
        if ("pull".equals(request.path("type").asText())) return read(h,id,user,base,limit);
        if (!"submit".equals(request.path("type").asText()) || base<0) throw new Invalid();
        requireWriter(h);
        drain.checkWrite(id,connection);
        String client=uuid(request.path("client")), op=uuid(request.path("op"));
        JsonNode steps=request.path("steps");
        if (!steps.isArray() || steps.isEmpty() || steps.size()>128) throw new Invalid();
        String encoded=json.writeValueAsString(steps);
        String fingerprint=hash(base+"\n"+encoded);
        if (base!=h.version) {
            checkRetry(id,user,client,op,fingerprint);
            return read(h,id,user,base,limit);
        }

        if (queue!=null) {
            checkRetry(id,user,client,op,fingerprint);
            queue.submit(id,instance,user,client,op,base,encoded,request.path("ordered").asBoolean(false));
            // Also check permissions after waiting. A lost response is recovered by pull.
            Head latest=head(id,user,false);
            requireWriter(latest);
            if (latest.version<=base) throw new DraftDrain.Busy();
            return read(latest,id,user,base,limit);
        }

        // Most simultaneous submissions start at the same base. Give the first
        // validator a short head start outside SQL, then recheck access. The DB
        // remains authoritative even if another instance wins or the wait expires.
        var key=new Position(id,base);
        var done=new CountDownLatch(1);
        var first=validating.putIfAbsent(key,done);
        try {
            if (first!=null) {
                first.await(100,TimeUnit.MILLISECONDS);
                h=head(id,user,false);
                requireWriter(h);
                drain.checkWrite(id,connection);
                if (h.version!=base) {
                    checkRetry(id,user,client,op,fingerprint);
                    return read(h,id,user,base,limit);
                }
            }
            return commit(id,user,connection,instance,h,client,op,steps,encoded,fingerprint,limit);
        } finally {
            if (first==null) {
                validating.remove(key,done);
                done.countDown();
            }
        }
    }

    private Result commit(String id,long user,String connection,String instance,Head h,
                          String client,String op,JsonNode steps,String encoded,String fingerprint,int limit) throws Exception {
        long base=h.version;
        // No network call under a row lock. The final check serializes
        // competing writers and checks membership again after validation.
        var payload=json.writeValueAsBytes(Map.of("doc",json.readTree(documents.load(id,h.version,h.seq,h.hash)),"steps",steps,"version",SCHEMA));
        var checked=engine("apply-steps",payload);
        String doc=checked.required("doc").textValue(), digest=hash(doc);
        if (!digest.equals(checked.required("hash").textValue())) throw new Invalid();
        long version=Math.addExact(base,steps.size());
        record Outcome(Head head,boolean inserted) {}
        Outcome outcome=tx.execute(status -> {
            Head current=head(id,user,true);
            requireWriter(current);
            drain.checkWrite(id,connection);
            checkRetry(id,user,client,op,fingerprint);
            if (current.version!=base) return new Outcome(current,false);
            if (!current.hash.equals(h.hash)) throw new Invalid();
            if (cluster!=null) cluster.checkWrite(instance);
            db.update("""
                    INSERT INTO article_collab_op(session_id,batch_seq,base_version,version,user_id,
                    client_id,op_id,request_hash,steps_json,doc_hash) VALUES (?,?,?,?,?,?,?,?,?,?)
                    """,id,current.seq+1,base,version,user,client,op,fingerprint,encoded,digest);
            documents.advance(id,version,current.seq+1,current.checkpoint,digest,doc,false);
            return new Outcome(new Head(version,current.seq+1,current.checkpoint,digest,current.role),true);
        });
        if (outcome==null) throw new Invalid();
        Head accepted=outcome.head;
        // A competing commit may have the same end version and digest. Identify the
        // winner by whether this transaction performed the insert, not by version.
        if (!outcome.inserted) return read(accepted,id,user,base,limit);
        documents.remember(id,version,accepted.seq,digest,doc);
        rememberCommit(id,base,version,user,client,op,encoded,digest);
        return new Result(read(accepted,id,user,base,1).message,true,accepted.version);
    }

    void rememberCommit(String id,long base,long version,long user,String client,String op,String encoded,String digest) {
        var batch=json.createObjectNode().put("author",Long.toString(user)).put("client",client)
                .put("op",op).put("base",base).put("version",version).put("steps",encoded).put("hash",digest);
        commits.put(new Position(id,base),batch);
    }
}
