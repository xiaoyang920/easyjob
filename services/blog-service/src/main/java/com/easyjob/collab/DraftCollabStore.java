package com.easyjob.collab;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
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
    private final TransactionTemplate tx;
    private final ObjectMapper json = new ObjectMapper();
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
    private final URI engine;
    private final String secret;

    public DraftCollabStore(JdbcTemplate db, TransactionTemplate tx, int port, String secret) {
        this.db = db;
        this.tx = tx;
        this.engine = URI.create("http://127.0.0.1:" + port + "/internal/doc/apply-steps");
        if (secret == null || secret.length() < 32) throw new IllegalArgumentException("Missing engine secret");
        this.secret = secret;
    }

    record Head(long version, long seq, String doc, String hash, String role) {}
    record Result(String message, boolean changed) {}
    static final class Denied extends RuntimeException {}
    static final class ReadOnly extends RuntimeException {}
    static final class Invalid extends RuntimeException {}

    private Head head(String id, long user, boolean lock) {
        var heads = db.query("""
                SELECT head_version,batch_seq,snapshot_doc_json,snapshot_doc_hash
                FROM article_collab_session WHERE session_id=? AND state='ACTIVE'
                AND schema_version=? AND (
                    (article_id IS NULL AND revision_id IS NULL AND revision_lock_version IS NULL)
                    OR (article_id IS NOT NULL AND revision_id IS NOT NULL AND revision_lock_version IS NOT NULL)
                )
                """ + (lock ? " FOR UPDATE" : ""),
                (r,i) -> new Head(r.getLong(1),r.getLong(2),r.getString(3),r.getString(4),""),id,SCHEMA);
        if (heads.size()!=1) throw new Denied();
        var roles = db.queryForList("""
                SELECT member_role FROM article_collab_member
                WHERE session_id=? AND user_id=? AND revoked_at IS NULL
                """ + (lock ? " FOR UPDATE" : ""),String.class,id,user);
        if (roles.size()!=1) throw new Denied();
        Head h=heads.getFirst();
        if (!hash(h.doc).equals(h.hash)) throw new Invalid();
        return new Head(h.version,h.seq,h.doc,h.hash,roles.getFirst());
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
        var members=db.query("""
                SELECT m.user_id,u.nick_name,m.member_role
                FROM article_collab_session s JOIN article_collab_member m ON m.session_id=s.session_id
                JOIN user_info u ON u.user_id=m.user_id
                WHERE s.session_id=? AND s.state='ACTIVE' AND s.schema_version=?
                AND m.revoked_at IS NULL AND u.status=1
                """,(r,i)->new Participant(r.getString(1),r.getString(2),r.getString(3)),id,SCHEMA);
        if(members.stream().noneMatch(m->m.user.equals(Long.toString(user))))throw new Denied();
        return members;
    }

    private void requireWriter(Head head) {
        if ("VIEWER".equals(head.role)) throw new ReadOnly();
        if (!"EDITOR".equals(head.role) && !"OWNER".equals(head.role)) throw new Denied();
    }

    // Send one committed batch at a time, including after a lost ACK. A
    // reconnect at a non-boundary version must never skip any steps.
    private Result read(Head h, String id, long user, long base) throws Exception {
        var response=json.createObjectNode().put("role",h.role).put("head",h.version)
                .put("user", Long.toString(user)).put("schema",SCHEMA);
        if (base==-1) {
            response.put("type","snapshot").put("doc",h.doc).put("hash",h.hash);
        } else if (base==h.version) {
            response.put("type","ready").put("hash",h.hash);
        } else {
            if (base<0 || base>h.version) throw new Invalid();
            var batch=db.query("""
                    SELECT user_id,client_id,op_id,version,steps_json,doc_hash
                    FROM article_collab_op WHERE session_id=? AND base_version=?
                    """,(r,i)->response.put("type","commit").put("author",r.getString(1))
                    .put("client",r.getString(2)).put("op",r.getString(3)).put("base",base)
                    .put("version",r.getLong(4)).put("steps",r.getString(5)).put("hash",r.getString(6)),id,base);
            if (batch.size()!=1) throw new Invalid();
        }
        return new Result(json.writeValueAsString(response),false);
    }

    private void checkRetry(String id,long user,String client,String op,String requestHash) {
        var rows=db.queryForList("""
                SELECT request_hash FROM article_collab_op
                WHERE session_id=? AND user_id=? AND client_id=? AND op_id=?
                """,String.class,id,user,client,op);
        if (!rows.isEmpty() && !rows.getFirst().equals(requestHash)) throw new Invalid();
    }

    JsonNode engine(String action,byte[] payload) throws Exception {
        var call=HttpRequest.newBuilder(engine.resolve(action)).timeout(Duration.ofSeconds(3))
                .header("Authorization","Bearer "+secret).header("Content-Type","application/json")
                .POST(HttpRequest.BodyPublishers.ofByteArray(payload)).build();
        var answer=http.send(call,HttpResponse.BodyHandlers.ofByteArray());
        if (answer.statusCode()!=200) throw new Invalid();
        var checked=json.readTree(answer.body());
        return checked;
    }

    public Result handle(long user, JsonNode request) throws Exception {
        String id=uuid(request.path("session"));
        if (!request.path("base").isIntegralNumber() || !request.path("base").canConvertToLong()
                || !request.path("schema").isInt() || request.path("schema").intValue()!=SCHEMA) throw new Invalid();
        long base=request.get("base").longValue();
        Head h=head(id,user,false);
        if ("pull".equals(request.path("type").asText())) return read(h,id,user,base);
        if (!"submit".equals(request.path("type").asText()) || base<0) throw new Invalid();
        requireWriter(h);
        String client=uuid(request.path("client")), op=uuid(request.path("op"));
        JsonNode steps=request.path("steps");
        if (!steps.isArray() || steps.isEmpty() || steps.size()>128) throw new Invalid();
        String encoded=json.writeValueAsString(steps);
        String fingerprint=hash(base+"\n"+encoded);
        checkRetry(id,user,client,op,fingerprint);
        if (base!=h.version) return read(h,id,user,base);

        // No network call under a row lock. The final check serializes
        // competing writers and checks membership again after validation.
        var payload=json.writeValueAsBytes(Map.of("doc",json.readTree(h.doc),"steps",steps,"version",SCHEMA));
        var checked=engine("apply-steps",payload);
        String doc=checked.required("doc").textValue(), digest=hash(doc);
        if (!digest.equals(checked.required("hash").textValue())) throw new Invalid();
        long version=Math.addExact(base,steps.size());
        Boolean changed=tx.execute(status -> {
            Head current=head(id,user,true);
            requireWriter(current);
            checkRetry(id,user,client,op,fingerprint);
            if (current.version!=base) return false;
            if (!current.hash.equals(h.hash)) throw new Invalid();
            db.update("""
                    INSERT INTO article_collab_op(session_id,batch_seq,base_version,version,user_id,
                    client_id,op_id,request_hash,steps_json,doc_hash) VALUES (?,?,?,?,?,?,?,?,?,?)
                    """,id,current.seq+1,base,version,user,client,op,fingerprint,encoded,digest);
            db.update("""
                    UPDATE article_collab_session SET head_version=?,batch_seq=batch_seq+1,
                    snapshot_doc_json=?,snapshot_doc_hash=? WHERE session_id=?
                    """,version,doc,digest,id);
            return true;
        });
        return new Result(read(head(id,user,false),id,user,base).message,Boolean.TRUE.equals(changed));
    }
}
