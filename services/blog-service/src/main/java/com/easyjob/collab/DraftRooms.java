package com.easyjob.collab;

import com.easyjob.dto.ArticleCreateDTO;
import com.easyjob.exception.BusinessException;
import com.easyjob.service.ArticleRevisionService;
import com.easyjob.utils.HtmlContentSanitizer;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import java.util.*;

@Service
@ConditionalOnProperty(name="easyjob.collab.enabled",havingValue="true")
public class DraftRooms {
    private static final org.slf4j.Logger log=org.slf4j.LoggerFactory.getLogger(DraftRooms.class);
    private final JdbcTemplate db;
    private final TransactionTemplate tx;
    private final DraftCollabStore store;
    private final ArticleRevisionService revisions;
    final DraftComments comments;
    private final ObjectMapper json=new ObjectMapper();

    public DraftRooms(JdbcTemplate db, PlatformTransactionManager manager, DraftCollabStore store, ArticleRevisionService revisions) {
        this.revisions=revisions;
        this.db=db;
        this.tx=new TransactionTemplate(manager);
        this.store=store;
        comments=new DraftComments(db,tx,store);
    }

    private record Draft(long revision, long lock, String payload, String room) {}
    boolean eligible(long user) { return store.pilot.includes(user); }
    boolean eligible(long user,String id) {
        if (eligible(user)) return true;
        if (!store.pilot.eligibleFor(user,id)) return false;
        try {
            var head=store.head(id,user,false);
            return "EDITOR".equals(head.role()) || "VIEWER".equals(head.role());
        } catch(DraftCollabStore.Denied denied) { return false; }
    }
    private record Snapshot(long article, long revision, long lock, long version, long seq, String hash) {}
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
        store.pilot.require(user);
        var rows=db.query("""
                SELECT article_id,revision_id,revision_lock_version,head_version,batch_seq,COALESCE(head_doc_hash,snapshot_doc_hash)
                FROM article_collab_session WHERE session_id=? AND owner_id=? AND state='ACTIVE'
                AND article_id IS NOT NULL AND schema_version=?
                """+(lock?" FOR UPDATE":""),
                (r,i)->new Snapshot(r.getLong(1),r.getLong(2),r.getLong(3),r.getLong(4),
                        r.getLong(5),r.getString(6)),id,user,DraftCollabStore.SCHEMA);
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
        store.pilot.require(user);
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

    private static final List<String> SETTINGS=List.of("title","summary","coverImage","categoryId","isOriginal","tagNames");

    // A shared URL gives members the document title, never the author's edit payload.
    public Map<String,Object> settings(long user,String id) throws Exception {
        if (!store.pilot.eligibleFor(user,id)) throw forbidden();
        var rows=new NamedParameterJdbcTemplate(db).query("""
                SELECT s.owner_id,s.article_id,r.revision_id,r.lock_version,
                    IF(s.owner_id=:user,JSON_REMOVE(r.payload,'$.content'),JSON_OBJECT('title',r.payload->'$.title'))
                FROM article_collab_session s
                JOIN article_collab_member m ON m.session_id=s.session_id AND m.user_id=:user
                JOIN article_revision r ON r.revision_id=s.revision_id AND r.collab_session_id=s.session_id
                   AND r.article_id=s.article_id AND r.author_id=s.owner_id AND r.lock_version=s.revision_lock_version
                   AND r.is_current=1 AND r.deleted=0 AND r.state=0
                WHERE s.session_id=:id AND s.state='ACTIVE' AND s.schema_version=:schema
                  AND s.owner_id IN (:owners) AND m.revoked_at IS NULL AND (m.via_link=FALSE OR s.share_token IS NOT NULL)
                """,Map.of("id",id,"user",user,"owners",store.pilot.allowedOwners(),"schema",DraftCollabStore.SCHEMA),
                (r,i)->new SettingsRow(r.getLong(1),r.getString(2),r.getString(3),r.getLong(4),r.getString(5)));
        if(rows.size()!=1)throw forbidden();
        var row=rows.getFirst();
        var data=json.readValue(row.payload,new TypeReference<Map<String,Object>>(){});
        if(row.owner!=user)return Map.of("title",data.get("title"));
        data.keySet().retainAll(SETTINGS);
        data.put("articleId",row.article);
        data.put("revisionId",row.revision);
        data.put("lockVersion",row.lock);
        return data;
    }
    private record SettingsRow(long owner,String article,String revision,long lock,String payload) {}

    public long saveSettings(long user,String id,ArticleCreateDTO input) throws Exception {
        Snapshot before=owner(id,user,false);
        if(!Long.toString(before.revision).equals(input.getExpectedRevisionId())
                || !Objects.equals(input.getExpectedLockVersion(),before.lock))throw conflict();
        Draft source=draft(before.article,user,false);
        if(!id.equals(source.room) || source.revision!=before.revision || source.lock!=before.lock)throw conflict();
        var data=json.readValue(source.payload,new TypeReference<TreeMap<String,Object>>(){});
        return tx.execute(status->{
            // Match finish's owner -> article -> revision -> session order. Body commits
            // may advance independently. Only the paired revision locks change here.
            if(!source.equals(draft(before.article,user,true)))throw conflict();
            data.putAll(revisions.validatedSettings(input,false));
            String payload;
            try { payload=json.writeValueAsString(data); }
            catch(Exception invalid) { throw new IllegalStateException(invalid); }
            var current=owner(id,user,true);
            if(current.lock!=source.lock || current.revision!=source.revision || current.article!=before.article)
                throw conflict();
            if(db.update("""
                    UPDATE article_revision SET payload=?,content_hash=?,lock_version=lock_version+1,updated_at=NOW(3)
                    WHERE revision_id=? AND collab_session_id=? AND lock_version=? AND state=0
                    """,payload,DraftCollabStore.hash(payload),source.revision,id,source.lock)!=1
                || db.update("""
                    UPDATE article_collab_session SET revision_lock_version=revision_lock_version+1
                    WHERE session_id=? AND revision_lock_version=? AND state='ACTIVE'
                    """,id,source.lock)!=1)throw conflict();
            return source.lock+1;
        });
    }

    public record Document(String session,String title,String ownerName,String role,long updatedAt) {}
    public record Documents(List<Document> records,boolean hasMore) {}

    // Scope by authenticated identity before paging. Standalone trials, closed rooms,
    // stale revision bindings and owners outside the current pilot must stay private.
    public Documents documents(long user,String scope,String search,int page) {
        store.pilot.require(user);
        String ownership=switch (scope) {
            case "all" -> "";
            case "owned" -> " AND s.owner_id=:user ";
            case "shared" -> " AND s.owner_id<>:user ";
            default -> throw new BusinessException(400,"协作筛选条件无效");
        };
        if (page<1 || page>10000 || search.length()>100)
            throw new BusinessException(400,"请检查页码和搜索长度");
        int size=12;
        var rows=new NamedParameterJdbcTemplate(db).query("""
                SELECT s.session_id,JSON_UNQUOTE(JSON_EXTRACT(r.payload,'$.title')) AS title,
                       u.nick_name,m.member_role,
                       UNIX_TIMESTAMP(COALESCE(o.created_at,r.updated_at,s.updated_at))*1000 AS modified
                FROM article_collab_member m
                JOIN article_collab_session s ON s.session_id=m.session_id
                JOIN article_revision r ON r.revision_id=s.revision_id AND r.collab_session_id=s.session_id
                     AND r.article_id=s.article_id AND r.author_id=s.owner_id AND r.lock_version=s.revision_lock_version
                     AND r.is_current=1 AND r.deleted=0 AND r.state=0
                JOIN user_info u ON u.user_id=s.owner_id AND u.status=1
                LEFT JOIN article_collab_op o ON o.session_id=s.session_id AND o.batch_seq=s.batch_seq
                WHERE m.user_id=:user AND m.revoked_at IS NULL AND s.state='ACTIVE'
                  AND s.schema_version=:schema AND s.owner_id IN (:owners)
                  AND (m.via_link=FALSE OR s.share_token IS NOT NULL)
                """+ownership+"""
                  AND (:query='' OR LOCATE(:query,JSON_UNQUOTE(JSON_EXTRACT(r.payload,'$.title')))>0)
                ORDER BY modified DESC,s.session_id DESC LIMIT :limit OFFSET :offset
                """,Map.of("user",user,"owners",store.pilot.allowedOwners(),"schema",DraftCollabStore.SCHEMA,
                        "query",search.strip(),"limit",size+1,"offset",(page-1)*size),
                (r,i)->new Document(r.getString(1),r.getString(2),r.getString(3),r.getString(4),r.getLong(5)));
        return new Documents(rows.stream().limit(size).toList(),rows.size()>size);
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
        store.pilot.require(user);
        var rows=db.query("""
                SELECT share_token FROM article_collab_session
                WHERE session_id=? AND owner_id=? AND state='ACTIVE'
                AND article_id IS NOT NULL AND schema_version=?
                """,(r,i)->new Sharing(r.getString(1)),id,user,DraftCollabStore.SCHEMA);
        if(rows.size()!=1)throw forbidden();
        return rows.getFirst();
    }

    public Sharing setSharing(long user,String id,boolean enabled) {
        store.pilot.require(user);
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
        if(token==null || !store.pilot.eligibleFor(user,id))throw forbidden();
        tx.executeWithoutResult(status->{
            if(db.queryForList("SELECT user_id FROM user_info WHERE user_id=? AND status=1 FOR UPDATE",user).isEmpty())
                throw forbidden();
            // Serialize with disabling the link, removing a member and finishing the room.
            var owners=db.queryForList("""
                    SELECT owner_id FROM article_collab_session
                    WHERE session_id=? AND state='ACTIVE' AND article_id IS NOT NULL
                    AND schema_version=? AND share_token=? FOR UPDATE
                    """,Long.class,id,DraftCollabStore.SCHEMA,token.toString());
            if(owners.isEmpty() || !eligible(owners.getFirst()))
                throw new BusinessException(403,"分享链接已失效，请向作者索取新链接");
            var existing=db.query("""
                    SELECT revoked_at IS NULL FROM article_collab_member
                    WHERE session_id=? AND user_id=? FOR UPDATE
                    """,(r,i)->r.getBoolean(1),id,user);
            if(!existing.isEmpty()) {
                if(!existing.getFirst())throw new BusinessException(403,"你已被移除，请联系作者重新添加");
                return;
            }
            // Room guests may reopen an existing grant. Only pilots can self-enroll via a link.
            store.pilot.require(user);
            db.update("""
                    INSERT INTO article_collab_member(session_id,user_id,member_role,via_link)
                    VALUES(?,?,'VIEWER',TRUE)
                    """,id,user);
        });
    }

    public void change(long user,String id,long member,String role) {
        store.pilot.require(user);
        if(member<=0 || member==user || role==null || !Set.of("EDITOR","VIEWER","REVOKE").contains(role))
            throw new BusinessException(400,"成员或角色无效");
        tx.executeWithoutResult(status->{
            // Keep the same user -> room lock order as join. Only report eligibility to an owner.
            boolean grantable = !role.equals("REVOKE") && store.pilot.eligibleFor(member,id) && !db.queryForList(
                    "SELECT user_id FROM user_info WHERE user_id=? AND status=1 FOR UPDATE",member).isEmpty();
            owner(id,user,true);
            if(role.equals("REVOKE")){
                db.update("UPDATE article_collab_member SET revoked_at=NOW(3) WHERE session_id=? AND user_id=?",id,member);
            } else {
                if(!grantable)throw new BusinessException(404,"没有找到可参与内测的用户");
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

    private Set<Long> writers(String id) {
        return new HashSet<>(db.queryForList("""
                SELECT user_id FROM article_collab_member WHERE session_id=? AND revoked_at IS NULL
                AND member_role IN ('OWNER','EDITOR')
                """,Long.class,id));
    }

    public record Version(long version,String title,String createdAt,String hash) {}
    private record Saved(String body,String hash) {}

    public List<Version> versions(long user,String id,Long before) {
        owner(id,user,false);
        return db.query("""
                SELECT version,title,DATE_FORMAT(created_at,'%Y-%m-%d %H:%i:%s'),doc_hash
                FROM article_collab_version WHERE session_id=? AND version<? ORDER BY version DESC LIMIT 20
                """,(r,i)->new Version(r.getLong(1),r.getString(2),r.getString(3),r.getString(4)),
                id,before==null?Long.MAX_VALUE:before);
    }

    private Saved saved(String id,long version) {
        var rows=db.query("SELECT doc_json,doc_hash FROM article_collab_version WHERE session_id=? AND version=?",
                (r,i)->new Saved(r.getString(1),r.getString(2)),id,version);
        if(rows.isEmpty())throw new BusinessException(404,"该版本不存在");
        var row=rows.getFirst();
        if(!row.hash.equals(DraftCollabStore.hash(row.body)))throw inconsistent(id,version);
        return row;
    }

    public String preview(long user,String id,long version) {
        owner(id,user,false);
        return saved(id,version).body;
    }

    private static BusinessException inconsistent(String id,long version) {
        log.error("Collaboration validation failed room={} version={}",id,version);
        return new BusinessException(500,"协作版本校验失败，已停止操作，请联系管理员");
    }

    @FunctionalInterface
    private interface DocumentRead<T> { T run() throws Exception; }

    private <T> T checked(String id,long version,DocumentRead<T> action) throws Exception {
        try {
            return action.run();
        } catch (DraftDrain.Busy retry) {
            throw conflict();
        } catch (DraftCollabStore.Invalid | com.fasterxml.jackson.core.JsonProcessingException invalid) {
            throw inconsistent(id,version);
        } catch (java.io.IOException | InterruptedException unavailable) {
            if (unavailable instanceof InterruptedException) Thread.currentThread().interrupt();
            throw new BusinessException(503,"协作引擎暂不可用，请稍后重试");
        }
    }

    private String load(String id,Snapshot head) throws Exception {
        return checked(id,head.version,()->store.documents.load(id,head.version,head.seq,head.hash));
    }

    // Caller holds the session lock. Never infer backup status from a user-controlled title.
    private void keep(long user,String id,Snapshot head,String body,String title,boolean automatic) {
        if (!db.queryForList("SELECT version FROM article_collab_version WHERE session_id=? AND version=?",
                Long.class,id,head.version).isEmpty()) return;
        if (!automatic && db.queryForObject("""
                SELECT COUNT(*) FROM article_collab_version WHERE session_id=? AND automatic=FALSE
                """,Long.class,id)>=100)
            throw new BusinessException(409,"已达到本次协作的 100 个命名版本上限，正文仍会自动同步");
        db.update("""
                INSERT INTO article_collab_version(session_id,version,saved_by,title,doc_json,doc_hash,automatic)
                VALUES(?,?,?,?,?,?,?)
                """,id,head.version,user,title,body,head.hash,automatic);
        if (automatic) {
            var cutoff=db.queryForList("""
                    SELECT version FROM article_collab_version WHERE session_id=? AND automatic=TRUE
                    ORDER BY version DESC LIMIT 1 OFFSET 20
                    """,Long.class,id);
            if (!cutoff.isEmpty()) db.update("""
                    DELETE FROM article_collab_version WHERE session_id=? AND automatic=TRUE AND version<=?
                    """,id,cutoff.getFirst());
        }
    }

    public void save(long user,String id,long version,String hash,String title) throws Exception {
        Snapshot head=owner(id,user,false);
        if(head.version!=version || !head.hash.equals(hash))throw conflict();
        if(title==null || title.isBlank() || title.length()>80)throw new BusinessException(400,"请输入 1 至 80 字的版本名称");
        String body=load(id,head);
        tx.executeWithoutResult(status->{
            if(!head.equals(owner(id,user,true)))throw conflict();
            keep(user,id,head,body,title.strip(),false);
        });
    }

    public void restore(long user,String id,long target,long version,String hash) throws Exception {
        Snapshot head=owner(id,user,false);
        if(head.version!=version || !head.hash.equals(hash))throw conflict();
        var saved=saved(id,target);
        if(saved.hash.equals(hash))throw new BusinessException(409,"当前内容与所选版本相同");
        String body=load(id,head);
        // Append one standard ProseMirror replace step. No version rewind or deletion of history.
        var replacement=checked(id,version,()->store.engine("restore",json.writeValueAsBytes(Map.of("version",DraftCollabStore.SCHEMA,
                "doc",json.readTree(body),"target",json.readTree(saved.body)))));
        if(!saved.body.equals(replacement.path("doc").asText()) ||
                !replacement.path("steps").isArray() || replacement.get("steps").size()!=1)throw inconsistent(id,version);
        String steps=json.writeValueAsString(replacement.get("steps"));
        String fingerprint=DraftCollabStore.hash(version+"\n"+steps);
        var writers=writers(id);
        if(!writers.contains(user))throw forbidden();
        store.coordinate(id,writers,version,hash,false,()->{
            if(!head.equals(owner(id,user,true)) || !writers.equals(writers(id)))throw conflict();
            keep(user,id,head,body,"恢复前自动保留",true);
            db.update("""
                    INSERT INTO article_collab_op(session_id,batch_seq,base_version,version,user_id,
                    client_id,op_id,request_hash,steps_json,doc_hash) VALUES(?,?,?,?,?,?,?,?,?,?)
                    """,id,head.seq+1,version,version+1,user,UUID.randomUUID().toString(),UUID.randomUUID().toString(),
                    fingerprint,steps,saved.hash);
            store.documents.advance(id,version+1,head.seq+1,head.seq,saved.hash,saved.body,true);
        });
        store.documents.remember(id,version+1,head.seq+1,saved.hash,saved.body);
    }

    public String finish(long user,String id,long version,String hash,boolean submit) throws Exception {
        return finish(user,id,version,hash,submit,null);
    }
    public String finish(long user,String id,long version,String hash,boolean submit,Long settingsVersion) throws Exception {
        Snapshot head=owner(id,user,false);
        if(settingsVersion!=null && settingsVersion!=head.lock)throw conflict();
        if(head.version!=version || !head.hash.equals(hash))throw conflict();
        String body=load(id,head);
        String html=verifyExport(body);
        Draft before=draft(head.article,user,false);
        var payload=json.readValue(before.payload,new TypeReference<TreeMap<String,Object>>(){});
        payload.put("content",html);
        String serialized=json.writeValueAsString(payload);
        var writers=writers(id);
        if (!writers.contains(user)) throw forbidden();
        store.coordinate(id,writers,version,hash,true,()->{
            Draft latest=draft(head.article,user,true);
            if(!before.equals(latest) || latest.lock!=head.lock || latest.revision!=head.revision ||
                    !id.equals(latest.room) || !head.equals(owner(id,user,true)) || !writers.equals(writers(id)))throw conflict();
            if(db.update("""
                    UPDATE article_revision SET payload=?,content_hash=?,collab_session_id=NULL,
                    lock_version=lock_version+1,updated_at=NOW(3)
                    WHERE revision_id=? AND lock_version=? AND collab_session_id=? AND state=0
                    """,serialized,DraftCollabStore.hash(serialized),latest.revision,latest.lock,id)!=1)throw conflict();
            if (submit) {
                // The ordinary review service joins this transaction. Validation failures
                // roll back the body, lock version, room binding and review log together.
                var result=revisions.submit(user,head.article,Long.toString(head.revision),latest.lock+1);
                if (!(result.get("state") instanceof Number state) || state.intValue()!=ArticleRevisionService.PENDING)
                    throw conflict();
                String reviewed=db.queryForObject("""
                        SELECT JSON_UNQUOTE(JSON_EXTRACT(payload,'$.content')) FROM article_revision
                        WHERE revision_id=? AND state=1 AND collab_session_id IS NULL
                        """,String.class,latest.revision);
                if (!html.equals(reviewed)) throw new BusinessException(409,"审核正文与预览不一致，已恢复协作");
            }
            store.documents.advance(id,head.version,head.seq,head.seq,head.hash,body,true);
            if (db.update("UPDATE article_collab_session SET state='CLOSED',share_token=NULL WHERE session_id=? AND state='ACTIVE'",id)!=1)
                throw conflict();
        });
        return Long.toString(head.article);
    }
}
