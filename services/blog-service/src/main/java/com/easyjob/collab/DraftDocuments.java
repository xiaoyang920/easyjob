package com.easyjob.collab;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.github.benmanes.caffeine.cache.Cache;
import com.github.benmanes.caffeine.cache.Caffeine;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;

import java.time.Duration;
import java.util.Map;

import static com.easyjob.collab.DraftCollabStore.*;

/** Only materialized document bytes are cached. Always read authorization and the target head from SQL. */
final class DraftDocuments {
    private static final int INTERVAL=100;
    private static final ObjectMapper JSON=new ObjectMapper();
    private final JdbcTemplate db;
    private final DraftCollabStore store;
    private record Doc(long version,long seq,String hash,String body) {}
    private final Cache<String,Doc> cache=Caffeine.newBuilder().maximumWeight(32*1024*1024)
            .weigher((String key,Doc d)->512+d.body.length()*2)
            .expireAfterAccess(Duration.ofMinutes(10)).build();

    DraftDocuments(JdbcTemplate db,DraftCollabStore store) { this.db=db; this.store=store; }

    void remember(String id,long version,long seq,String digest,String body) {
        cache.asMap().compute(id,(key,old)->old!=null && old.seq>seq ? old : new Doc(version,seq,digest,body));
    }

    String load(String id,long version,long seq,String digest) throws Exception {
        Doc base=cache.getIfPresent(id);
        if (base==null || base.seq>seq || seq-base.seq>=INTERVAL) {
            base=db.queryForObject("""
                    SELECT COALESCE(snapshot_version,head_version),COALESCE(snapshot_batch_seq,batch_seq),
                           snapshot_doc_hash,snapshot_doc_json FROM article_collab_session WHERE session_id=?
                    """,(r,i)->new Doc(r.getLong(1),r.getLong(2),r.getString(3),r.getString(4)),id);
            if(base==null || !hash(base.body).equals(base.hash)) throw new Invalid();
            if(base.seq>seq) throw new DraftDrain.Busy(); // a newer checkpoint won the race
        }
        if (seq>base.seq) base=replay(id,base,seq);
        if (base.seq!=seq || base.version!=version || !base.hash.equals(digest)) throw new Invalid();
        remember(id,version,seq,digest,base.body);
        return base.body;
    }

    private record Batch(long seq,long base,long version,String steps,String digest,String request) {}

    private Doc replay(String id,Doc base,long target) throws Exception {
        if(target-base.seq>INTERVAL) throw new Invalid();
        var batches=db.query("""
                SELECT batch_seq,base_version,version,steps_json,doc_hash,request_hash
                FROM article_collab_op WHERE session_id=? AND batch_seq>? AND batch_seq<=? ORDER BY batch_seq
                """,(r,i)->new Batch(r.getLong(1),r.getLong(2),r.getLong(3),r.getString(4),r.getString(5),r.getString(6)),
                id,base.seq,target);
        long version=base.version, seq=base.seq;
        var group=JSON.createArrayNode();
        int chars=0;
        String body=base.body;
        for (var batch:batches) {
            var steps=JSON.readTree(batch.steps);
            if (batch.seq!=++seq || batch.base!=version || !steps.isArray() ||
                    batch.version!=version+steps.size() || !hash(version+"\n"+batch.steps).equals(batch.request))
                throw new Invalid();
            version=batch.version;
            group.addObject().put("hash",batch.digest).set("steps",steps);
            chars+=batch.steps.length();
            // Keep batch boundaries intact, including multi-step table operations.
            if (chars>=100000 || seq==target) {
                var payload=JSON.writeValueAsBytes(Map.of("version",SCHEMA,"doc",JSON.readTree(body),"batches",group));
                var result=store.engine("replay",payload);
                body=result.required("doc").asText();
                if(!hash(body).equals(batch.digest)) throw new Invalid();
                chars=0;
                group.removeAll();
            }
        }
        return new Doc(version,seq,hash(body),body);
    }

    // Runs inside the same transaction as the operation insert. Legacy rows have a full snapshot at the head.
    void advance(String id,long version,long seq,long checkpoint,String digest,String body,boolean force) {
        if(force || seq-checkpoint>=INTERVAL) {
            db.update("""
                    UPDATE article_collab_session SET head_version=?,batch_seq=?,head_doc_hash=?,
                    snapshot_version=?,snapshot_batch_seq=?,snapshot_doc_hash=?,snapshot_doc_json=?,snapshot_due_at=NULL
                    WHERE session_id=?
                    """,version,seq,digest,version,seq,digest,body,id);
        } else {
            db.update("""
                    UPDATE article_collab_session SET snapshot_version=COALESCE(snapshot_version,head_version),
                    snapshot_batch_seq=COALESCE(snapshot_batch_seq,batch_seq),
                    snapshot_due_at=COALESCE(snapshot_due_at,TIMESTAMPADD(SECOND,30,CURRENT_TIMESTAMP(3))),
                    head_version=?,batch_seq=?,head_doc_hash=? WHERE session_id=?
                    """,version,seq,digest,id);
        }
    }

    // Compare-and-set after replay. Never make a network call under a row lock.
    void flushDue() {
        var due=db.query("""
                SELECT session_id,head_version,batch_seq,head_doc_hash FROM article_collab_session
                WHERE state='ACTIVE' AND schema_version=? AND snapshot_due_at<=CURRENT_TIMESTAMP(3)
                ORDER BY snapshot_due_at LIMIT 32
                """,(r,i)->new Pending(r.getString(1),r.getLong(2),r.getLong(3),r.getString(4)),SCHEMA);
        for (var entry:due) {
            try {
                String body=load(entry.id,entry.version,entry.seq,entry.hash);
                db.update("""
                        UPDATE article_collab_session SET snapshot_doc_json=?,snapshot_doc_hash=head_doc_hash,
                        snapshot_version=head_version,snapshot_batch_seq=batch_seq,snapshot_due_at=NULL
                        WHERE session_id=? AND state='ACTIVE' AND head_version=? AND batch_seq=?
                        AND head_doc_hash=? AND snapshot_due_at IS NOT NULL
                        """,body,entry.id,entry.version,entry.seq,entry.hash);
            } catch (Exception failure) {
                if (failure instanceof InterruptedException) { Thread.currentThread().interrupt(); return; }
                LoggerFactory.getLogger(DraftDocuments.class).warn("Checkpoint deferred for {} ({})",entry.id,failure.getClass().getSimpleName());
            }
        }
    }
    private record Pending(String id,long version,long seq,String hash) {}
}
