package com.easyjob.collab;

import com.easyjob.exception.BusinessException;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.support.TransactionTemplate;

import java.util.*;

import static com.easyjob.collab.DraftCollabStore.*;

/** Private discussions have a lifetime and authorization boundary of one draft room. */
public final class DraftComments {
    private static final ObjectMapper JSON=new ObjectMapper();
    private final JdbcTemplate db;
    private final TransactionTemplate tx;
    private final DraftCollabStore store;

    DraftComments(JdbcTemplate db,TransactionTemplate tx,DraftCollabStore store) {
        this.db=db;
        this.tx=tx;
        this.store=store;
    }

    public record Selection(long version,String hash,int from,int to,String quote) {}
    public record Post(UUID id,UUID parent,String text,Long mention,Selection selection) {}
    public record Entry(String id,String parent,String author,String name,String text,String mention,
                        String mentionName,long createdAt,String quote,boolean resolved) {}
    public record Anchor(String id,long version,int from,int to) {}
    public record Discussion(long version,List<Entry> entries,List<Anchor> anchors,List<Participant> members,boolean updating) {}
    private record Page(long base,long end,String steps,String checksum) {}

    private static BusinessException denied() { return new BusinessException(403,"当前没有批注权限"); }
    private static BusinessException conflict() { return new BusinessException(409,"原文或讨论已变化，请刷新后重试"); }

    private Head access(String room,long user,boolean write) {
        try {
            var head=store.head(room,user,write);
            if(write) store.requireWriter(head);
            return head;
        } catch (Denied | ReadOnly e) { throw denied(); }
    }

    private List<Participant> members(String room,long user) {
        try { return store.participants(room,user); }
        catch (Denied e) { throw denied(); }
    }

    public void post(String room,long user,Post post) throws Exception {
        if(post.id==null || post.text==null || post.text.isBlank() || post.text.length()>2000 ||
                (post.selection==null)==(post.parent==null))
            throw new BusinessException(400,"请填写有效的批注，最多 2000 字");
        var selection=post.selection;
        var head=access(room,user,false);
        if ("VIEWER".equals(head.role())) throw denied();
        if(selection!=null) {
            // Verify the actual quote and PM coordinates outside the write transaction.
            if(head.version()!=selection.version || !head.hash().equals(selection.hash)) throw conflict();
            try {
                var body=store.documents.load(room,head.version(),head.seq(),head.hash());
                var request=Map.of("version",SCHEMA,"doc",JSON.readTree(body),
                        "target",Map.of("from",selection.from,"to",selection.to));
                String quote=store.engine("comments",JSON.writeValueAsBytes(request)).required("quote").asText();
                if(quote.isBlank() || !quote.equals(selection.quote)) throw conflict();
            } catch (DraftDrain.Busy | Invalid e) { throw conflict(); }
        }
        tx.executeWithoutResult(status->{
            var latest=access(room,user,true);
            if(selection!=null && (latest.version()!=head.version() || !latest.hash().equals(head.hash())))
                throw conflict();
            var eligible=members(room,user);
            if(post.mention!=null && eligible.stream().noneMatch(p->p.user().equals(post.mention.toString())))
                throw new BusinessException(400,"只能提及当前协作成员");
            if(post.parent!=null && db.queryForList("""
                    SELECT comment_id FROM article_collab_comment WHERE session_id=? AND comment_id=?
                    AND parent_id IS NULL AND resolved=FALSE FOR UPDATE
                    """,room,post.parent.toString()).isEmpty()) throw conflict();
            if(!db.queryForList("SELECT comment_id FROM article_collab_comment WHERE session_id=? AND comment_id=?",
                    room,post.id.toString()).isEmpty()) throw conflict();
            if(Boolean.TRUE.equals(db.queryForObject("""
                    SELECT COUNT(*)>=500 OR (? AND COUNT(IF(parent_id IS NULL,1,NULL))>=100)
                    FROM article_collab_comment WHERE session_id=?
                    """,Boolean.class,selection!=null,room)))
                throw new BusinessException(409,"已达到本次内测的讨论数量上限");
            db.update("""
                    INSERT INTO article_collab_comment(session_id,comment_id,parent_id,author_id,mention_id,body,
                    original_text,anchor_version,start_pos,end_pos) VALUES (?,?,?,?,?,?,?,?,?,?)
                    """,room,post.id.toString(),post.parent==null?null:post.parent.toString(),user,post.mention,
                    post.text.strip(),selection==null?null:selection.quote,selection==null?null:selection.version,
                    selection==null?null:selection.from,selection==null?null:selection.to);
        });
    }

    public void resolve(String room,long user,UUID thread,boolean resolved) {
        tx.executeWithoutResult(status->{
            var current=access(room,user,true);
            members(room,user);
            int n=db.update("""
                    UPDATE article_collab_comment SET resolved=? WHERE session_id=? AND comment_id=?
                    AND parent_id IS NULL AND (author_id=? OR ?='OWNER')
                    """,resolved,room,thread.toString(),user,current.role());
            if(n!=1) throw denied();
        });
    }

    public Discussion list(String room,long user) throws Exception {
        return list(room,user,false);
    }

    public Discussion list(String room,long user,boolean anchorsOnly) throws Exception {
        // One consistent read snapshot. No engine calls while holding a connection.
        var board=tx.execute(status->{
            var head=access(room,user,false);
            if(anchorsOnly) {
                // Keep the editor underline independent of discussion bodies and the member list.
                var open=db.query("""
                        SELECT comment_id,anchor_version,start_pos,end_pos FROM article_collab_comment
                        WHERE session_id=? AND parent_id IS NULL AND resolved=FALSE AND start_pos>=0
                        ORDER BY created_at,comment_id
                        """,(r,i)->new Anchor(r.getString(1),r.getLong(2),r.getInt(3),r.getInt(4)),room);
                return new Discussion(head.version(),List.of(),open,List.of(),false);
            }
            var people=members(room,user);
            var positions=new ArrayList<Anchor>();
            var entries=db.query("""
                    SELECT c.*,u.nick_name AS author_name,m.nick_name AS mention_name
                    FROM article_collab_comment c LEFT JOIN user_info u ON c.author_id=u.user_id
                    LEFT JOIN user_info m ON c.mention_id=m.user_id
                    WHERE c.session_id=? ORDER BY c.created_at,c.comment_id
                    """,(r,i)->{
                String id=r.getString("comment_id"),parent=r.getString("parent_id");
                if(parent==null) positions.add(new Anchor(id,r.getLong("anchor_version"),
                        r.getInt("start_pos"),r.getInt("end_pos")));
                return new Entry(id,parent,r.getString("author_id"),r.getString("author_name"),
                        r.getString("body"),r.getString("mention_id"),r.getString("mention_name"),
                        r.getTimestamp("created_at").getTime(),r.getString("original_text"),r.getBoolean("resolved"));
            },room);
            return new Discussion(head.version(),entries,positions,people,false);
        });
        var mapped=project(room,board.version,board.anchors);
        access(room,user,false);
        if(mapped==null) return new Discussion(board.version,List.of(),List.of(),List.of(),true);
        return new Discussion(board.version,board.entries,mapped,board.members,false);
    }

    // Lazy checkpoints keep comment work out of the per-keystroke write path.
    // The accepted log is immutable. A slower reader cannot overwrite newer coordinates.
    private List<Anchor> project(String room,long target,List<Anchor> anchors) throws Exception {
        long base=anchors.stream().filter(a->a.from>=0).mapToLong(Anchor::version).min().orElse(target);
        for(int pass=0;base<target;pass++) {
            // An old discussion may span thousands of batches. Return only progress
            // until a bounded read can deliver coordinates at the requested version.
            if(pass==16) return null;
            var pages=db.query("""
                    SELECT base_version,version,steps_json,request_hash FROM article_collab_op
                    WHERE session_id=? AND base_version>=? AND version<=? ORDER BY base_version LIMIT 32
                    """,(r,i)->new Page(r.getLong(1),r.getLong(2),r.getString(3),r.getString(4)),room,base,target);
            long cursor=base;
            var steps=JSON.createArrayNode();
            int bytes=0;
            for(var page:pages) {
                int size=page.steps.getBytes(java.nio.charset.StandardCharsets.UTF_8).length;
                if(bytes>0 && bytes+size>1200000) break;
                if(page.base!=cursor || !hash(cursor+"\n"+page.steps).equals(page.checksum)) throw conflict();
                var batch=JSON.readTree(page.steps);
                if(!batch.isArray() || batch.size()==0 || page.end!=cursor+batch.size()) throw conflict();
                batch.forEach(steps::add);
                cursor=page.end;
                bytes+=size;
            }
            if(cursor==base) throw conflict();
            var input=Map.of("version",SCHEMA,"base",base,"steps",steps,"anchors",anchors);
            var response=store.engine("comments",JSON.writeValueAsBytes(input));
            var result=Arrays.asList(JSON.treeToValue(response.required("anchors"),Anchor[].class));
            if(result.size()!=anchors.size()) throw conflict();
            var updates=new ArrayList<Object[]>();
            for(int i=0;i<anchors.size();i++) {
                var old=anchors.get(i);
                var next=result.get(i);
                if(!next.id.equals(old.id) || next.version!=Math.max(old.version,cursor)) throw conflict();
                if(next.version>old.version) updates.add(new Object[]{next.version,next.from,next.to,room,next.id,old.version});
            }
            tx.executeWithoutResult(status->db.batchUpdate("""
                    UPDATE article_collab_comment SET anchor_version=?,start_pos=?,end_pos=?
                    WHERE session_id=? AND comment_id=? AND anchor_version=?
                    """,updates));
            anchors=result;
            base=cursor;
        }
        return anchors;
    }
}
