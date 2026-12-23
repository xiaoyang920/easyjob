package com.easyjob.collab;

import com.easyjob.exception.BusinessException;
import com.easyjob.utils.HtmlContentSanitizer;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import java.util.*;

@Service
@ConditionalOnProperty(name="easyjob.collab.enabled",havingValue="true")
public class DraftRooms {
    private final JdbcTemplate db;
    private final TransactionTemplate tx;
    private final DraftCollabStore store;
    private final ObjectMapper json=new ObjectMapper();

    public DraftRooms(JdbcTemplate db, PlatformTransactionManager manager, DraftCollabStore store) {
        this.db=db;
        this.tx=new TransactionTemplate(manager);
        this.store=store;
    }

    private record Draft(long revision, long lock, String payload, String room) {}
    private record Snapshot(long article, long revision, long lock, long version, String doc, String hash) {}
    public record Member(String userId, String name, String role, boolean viaLink) {}
    public record Sharing(String token) {}
    private static BusinessException conflict() {
        return new BusinessException(409,"草稿或协同版本已变化，请刷新后重试");
    }
    private static BusinessException forbidden() {
        return new BusinessException(403,"当前账号没有操作权限");
    }

    private Draft draft(long article,long user,boolean lock) {
        if(lock) {
            if(db.queryForList("SELECT user_id FROM user_info WHERE user_id=? AND status=1 FOR UPDATE",user).isEmpty())
                throw forbidden();
            // Pilot supports only never-published drafts. Keep the same lock order as revision writes.
            if(!db.queryForList("SELECT article_id FROM article_info WHERE article_id=? FOR UPDATE",article).isEmpty())
                throw new BusinessException(409,"只支持未发布的草稿开启协同");
        }
        var rows=db.query("""
                SELECT revision_id,lock_version,payload,collab_session_id FROM article_revision
                WHERE article_id=? AND author_id=? AND is_current=1 AND deleted=0 AND state=0
                """+(lock?" FOR UPDATE":""),
                (r,i)->new Draft(r.getLong(1),r.getLong(2),r.getString(3),r.getString(4)),article,user);
        if(rows.size()!=1)throw forbidden();
        return rows.getFirst();
    }

    private Snapshot owner(String id,long user,boolean lock) {
        var rows=db.query("""
                SELECT article_id,revision_id,revision_lock_version,head_version,snapshot_doc_json,snapshot_doc_hash
                FROM article_collab_session WHERE session_id=? AND owner_id=? AND state='ACTIVE'
                AND article_id IS NOT NULL AND schema_version=?
                """+(lock?" FOR UPDATE":""),
                (r,i)->new Snapshot(r.getLong(1),r.getLong(2),r.getLong(3),r.getLong(4),
                        r.getString(5),r.getString(6)),id,user,DraftCollabStore.SCHEMA);
        if(rows.size()!=1)throw forbidden();
        return rows.getFirst();
    }

    private String convert(String source,boolean importing) {
        try {
            var body=json.createObjectNode().put("version",DraftCollabStore.SCHEMA);
            if(importing)body.put("html",source);
            else body.set("doc",json.readTree(source));
            return store.engine("codec",json.writeValueAsBytes(body)).required(importing?"doc":"html").asText();
        } catch(DraftCollabStore.Invalid invalid) {
            throw new BusinessException(422,"正文含暂不支持的格式，原稿已保留");
        } catch(Exception unavailable) {
            throw new BusinessException(503,"协同转换服务暂不可用，请稍后重试");
        }
    }
    public String start(long user,long article,long revision,long lock) throws Exception {
        Draft before=draft(article,user,false);
        if(before.room!=null)return before.room;
        if(before.revision!=revision || before.lock!=lock)throw conflict();
        var payload=json.readTree(before.payload);
        if(payload.path("contentType").asInt()!=1 || !payload.path("content").isTextual())
            throw new BusinessException(422,"仅富文本草稿支持协同");
        String doc=convert(payload.get("content").asText(),true);
        verifyExport(doc);
        String id=UUID.randomUUID().toString();
        return tx.execute(status->{
            Draft current=draft(article,user,true);
            if(!current.equals(before))throw conflict();
            db.update("""
                    INSERT INTO article_collab_session(session_id,article_id,revision_id,owner_id,
                    schema_version,snapshot_doc_json,snapshot_doc_hash,revision_lock_version)
                    VALUES(?,?,?,?,?,?,?,?)
                    """,id,article,revision,user,DraftCollabStore.SCHEMA,doc,DraftCollabStore.hash(doc),lock+1);
            db.update("INSERT INTO article_collab_member(session_id,user_id,member_role) VALUES(?,?,'OWNER')",id,user);
            if(db.update("""
                    UPDATE article_revision SET collab_session_id=?,lock_version=lock_version+1,updated_at=NOW(3)
                    WHERE revision_id=? AND collab_session_id IS NULL AND lock_version=?
                    """,id,revision,lock)!=1)throw conflict();
            return id;
        });
    }

    public List<Member> members(long user,String id) {
        sharing(user,id);
        return db.query("""
                SELECT m.user_id,u.nick_name,m.member_role,m.via_link FROM article_collab_member m
                JOIN user_info u ON u.user_id=m.user_id
                WHERE m.session_id=? AND m.revoked_at IS NULL
                ORDER BY m.member_role='OWNER' DESC, m.via_link, m.user_id
                """,(r,i)->new Member(r.getString(1),r.getString(2),r.getString(3),r.getBoolean(4)),id);
    }

    // A room ID identifies the document. The independently revocable invite is
    // returned only to its owner and is never part of a socket payload.
    public Sharing sharing(long user,String id) {
        var rows=db.query("""
                SELECT share_token FROM article_collab_session
                WHERE session_id=? AND owner_id=? AND state='ACTIVE'
                AND article_id IS NOT NULL AND schema_version=?
                """,(r,i)->new Sharing(r.getString(1)),id,user,DraftCollabStore.SCHEMA);
        if(rows.size()!=1)throw forbidden();
        return rows.getFirst();
    }

    public Sharing setSharing(long user,String id,boolean enabled) {
        return tx.execute(status->{
            owner(id,user,true);
            if(enabled) {
                db.update("""
                        UPDATE article_collab_session SET share_token=?
                        WHERE session_id=? AND share_token IS NULL
                        """,UUID.randomUUID().toString(),id);
            } else {
                db.update("UPDATE article_collab_session SET share_token=NULL WHERE session_id=?",id);
                // Preserve explicit grants and individual bans across link changes.
                db.update("""
                        DELETE FROM article_collab_member
                        WHERE session_id=? AND via_link=TRUE AND revoked_at IS NULL
                        """,id);
            }
            return sharing(user,id);
        });
    }

    public void join(long user,String id,UUID token) {
        if(token==null)throw forbidden();
        tx.executeWithoutResult(status->{
            if(db.queryForList("SELECT user_id FROM user_info WHERE user_id=? AND status=1 FOR UPDATE",user).isEmpty())
                throw forbidden();
            // Serialize with disabling the link, removing a member and finishing the room.
            if(db.queryForList("""
                    SELECT session_id FROM article_collab_session
                    WHERE session_id=? AND state='ACTIVE' AND article_id IS NOT NULL
                    AND schema_version=? AND share_token=? FOR UPDATE
                    """,id,DraftCollabStore.SCHEMA,token.toString()).isEmpty())
                throw new BusinessException(403,"分享链接已失效，请向作者索取新链接");
            var existing=db.query("""
                    SELECT revoked_at IS NULL FROM article_collab_member
                    WHERE session_id=? AND user_id=? FOR UPDATE
                    """,(r,i)->r.getBoolean(1),id,user);
            if(!existing.isEmpty()) {
                if(!existing.getFirst())throw new BusinessException(403,"你已被移除，请联系作者重新添加");
                return;
            }
            db.update("""
                    INSERT INTO article_collab_member(session_id,user_id,member_role,via_link)
                    VALUES(?,?,'VIEWER',TRUE)
                    """,id,user);
        });
    }

    public void change(long user,String id,long member,String role) {
        if(member<=0 || member==user || role==null || !Set.of("EDITOR","VIEWER","REVOKE").contains(role))
            throw new BusinessException(400,"成员或角色无效");
        tx.executeWithoutResult(status->{
            if(!role.equals("REVOKE") && db.queryForList(
                    "SELECT user_id FROM user_info WHERE user_id=? AND status=1 FOR UPDATE",member).isEmpty())
                throw new BusinessException(404,"没有找到可用的用户");
            owner(id,user,true);
            if(role.equals("REVOKE")){
                db.update("UPDATE article_collab_member SET revoked_at=NOW(3) WHERE session_id=? AND user_id=?",id,member);
            } else {
                db.update("""
                        INSERT INTO article_collab_member(session_id,user_id,member_role) VALUES(?,?,?)
                        ON DUPLICATE KEY UPDATE member_role=?,revoked_at=NULL,via_link=FALSE
                        """,id,member,role,role);
            }
        });
    }

    private String verifyExport(String doc) {
        String html=HtmlContentSanitizer.clean(convert(doc,false),true);
        if(html.length()>300000 || !doc.equals(convert(html,true)))
            throw new BusinessException(422,"正文清洗后格式发生变化，已保留协同版本");
        return html;
    }

    public String finish(long user,String id,long version,String hash) throws Exception {
        Snapshot head=owner(id,user,false);
        if(head.version!=version || !head.hash.equals(hash) || !head.hash.equals(DraftCollabStore.hash(head.doc)))throw conflict();
        String html=verifyExport(head.doc);
        Draft before=draft(head.article,user,false);
        var payload=json.readValue(before.payload,new TypeReference<TreeMap<String,Object>>(){});
        payload.put("content",html);
        String serialized=json.writeValueAsString(payload);
        tx.executeWithoutResult(status->{
            Draft latest=draft(head.article,user,true);
            if(!before.equals(latest) || latest.lock!=head.lock || latest.revision!=head.revision ||
                    !id.equals(latest.room) || !head.equals(owner(id,user,true)))throw conflict();
            if(db.update("""
                    UPDATE article_revision SET payload=?,content_hash=?,collab_session_id=NULL,
                    lock_version=lock_version+1,updated_at=NOW(3)
                    WHERE revision_id=? AND lock_version=? AND collab_session_id=? AND state=0
                    """,serialized,DraftCollabStore.hash(serialized),latest.revision,latest.lock,id)!=1)throw conflict();
            db.update("UPDATE article_collab_session SET state='CLOSED',share_token=NULL WHERE session_id=?",id);
        });
        return Long.toString(head.article);
    }
}
