package com.easyjob.video;

import com.easyjob.dto.NotificationMessage;
import com.easyjob.exception.BusinessException;
import com.easyjob.service.ArticleAccessService;
import com.easyjob.service.NotificationService;
import lombok.RequiredArgsConstructor;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Map;

@Service
@RequiredArgsConstructor
@Transactional
public class VideoDiscussion {
    private final JdbcTemplate db;
    private final ArticleAccessService access;
    private final NotificationService notifications;
    private final VideoEvents events;

    private record Source(long owner, double duration) {}
    private record Post(long id, long user, long root, int likes) {}
    public record Page(List<Map<String,Object>> items, long total, int page, int size) {}

    private static BusinessException missing() {
        return new BusinessException(404, "视频或互动内容不可用");
    }

    private Source source(String video, boolean lock) {
        return db.query("SELECT owner_id,duration FROM video_interaction_source WHERE id=?" + (lock ? " FOR SHARE" : ""),
                (r,i) -> new Source(r.getLong(1), r.getDouble(2)), video).stream().findFirst().orElseThrow(VideoDiscussion::missing);
    }

    static String text(String value, int max) {
        String s = value == null ? "" : value.strip();
        if (s.isEmpty() || s.codePointCount(0, s.length()) > max ||
                s.codePoints().anyMatch(c -> Character.isISOControl(c) && c != '\n'))
            throw new BusinessException(400, "请输入 1 至 " + max + " 个有效字符");
        return s;
    }

    private static int offset(int page, int size) {
        if (page < 1 || page > 10000 || size < 1 || size > 50) throw new BusinessException(400, "分页参数无效");
        return (page-1)*size;
    }

    private Post post(String video, String kind, long id, boolean lock) {
        return db.query("""
                SELECT id,user_id,root_id,likes FROM video_post p
                WHERE video_id=? AND kind=? AND id=? AND removed=0
                AND (root_id=0 OR EXISTS(SELECT 1 FROM video_post r WHERE r.id=p.root_id AND r.removed=0))
                """ + (lock ? " FOR UPDATE" : ""),
                (r,i) -> new Post(r.getLong(1),r.getLong(2),r.getLong(3),r.getInt(4)),video,kind,id)
                .stream().findFirst().orElseThrow(VideoDiscussion::missing);
    }

    private static final String COMMENTS = """
            SELECT CAST(p.id AS CHAR) AS id,CAST(p.user_id AS CHAR) AS userId,u.nick_name AS nickname,u.avatar,
                   p.body AS text,CAST(NULLIF(p.root_id,0) AS CHAR) AS rootId,CAST(p.reply_to AS CHAR) AS replyTo,
                   ru.nick_name AS replyNickname,p.likes,p.replies,p.pinned,
                   EXISTS(SELECT 1 FROM video_post_like l WHERE l.post_id=p.id AND l.user_id=? AND l.active=1) AS liked,
                   CAST(UNIX_TIMESTAMP(p.created_at)*1000 AS SIGNED) AS createdAt
            FROM video_post p LEFT JOIN user_info u ON u.user_id=p.user_id
            LEFT JOIN video_post t ON t.id=p.reply_to AND t.removed=0
            LEFT JOIN user_info ru ON ru.user_id=t.user_id
            WHERE p.video_id=? AND p.kind='comments' AND p.removed=0
            """;

    // Normalize numeric EXISTS and BOOLEAN columns across MySQL driver settings.
    private static Map<String,Object> flags(Map<String,Object> row) {
        for (String field : List.of("pinned","liked")) {
            Object value = row.get(field);
            row.put(field,Boolean.TRUE.equals(value) || (value instanceof Number n && n.intValue() != 0));
        }
        return row;
    }

    @Transactional(readOnly=true)
    public Map<String,Object> detail(String video,Long uid,long id) {
        source(video,false);
        post(video,"comments",id,false);
        return flags(db.queryForMap(COMMENTS+" AND p.id=?",uid,video,id));
    }

    @Transactional(readOnly=true)
    public Page comments(String video, Long uid, long root, String sort, int page, int size) {
        int start = offset(page,size);
        String order = switch (sort) {
            case "hot" -> "p.pinned DESC,p.likes DESC,p.id DESC";
            case "latest" -> "p.pinned DESC,p.id DESC";
            default -> throw new BusinessException(400, "排序方式无效");
        };
        source(video,false);
        if (root != 0 && post(video,"comments",root,false).root != 0) throw missing();
        long count = db.queryForObject("""
                SELECT COUNT(*) FROM video_post WHERE video_id=? AND kind='comments' AND removed=0 AND root_id=?
                """, Long.class, video, root);
        return new Page(db.queryForList(COMMENTS + " AND p.root_id=? ORDER BY " + order + " LIMIT ? OFFSET ?",
                uid,video,root,size,start).stream().map(VideoDiscussion::flags).toList(), count,page,size);
    }

    @Transactional(readOnly=true)
    public Map<String,Object> bullets(String video, int from, int to, long after) {
        if (from < 0 || to <= from || to-from > 120000 || after < 0) throw new BusinessException(400,"弹幕时间范围无效");
        source(video,false);
        var items = db.queryForList("""
                SELECT CAST(id AS CHAR) AS id,CAST(user_id AS CHAR) AS userId,body AS text,at_ms AS atMs,color
                FROM video_post WHERE video_id=? AND kind='danmaku' AND removed=0
                AND at_ms>=? AND at_ms<? AND id>? ORDER BY id LIMIT 301
                """,video,from,to,after);
        return Map.of("items",items.subList(0,Math.min(300,items.size())),"hasMore",items.size()>300);
    }

    public Map<String,Object> bullet(String video, long uid, String body, Integer at, String color) {
        body = text(body,80);
        if (color == null) color = "#FFFFFF";
        if (!color.matches("#[0-9A-Fa-f]{6}") || body.contains("\n") || at == null || at < 0)
            throw new BusinessException(400,"弹幕格式无效");
        events.limit(uid,"danmaku",30);
        Source src = source(video,true);
        if (at >= src.duration*1000) throw new BusinessException(400,"弹幕时间超出视频时长");
        db.update("INSERT INTO video_post(video_id,user_id,kind,body,at_ms,color) VALUES(?,?,'danmaku',?,?,?)",
                video,uid,body,at,color);
        long id = lastId();
        events.changed(video,"danmaku.add",id);
        return Map.of("id",Long.toString(id),"userId",Long.toString(uid),"text",body,"atMs",at,"color",color);
    }

    // All inserts and the ID read share the Spring transaction's physical connection.
    private long lastId() {
        return db.queryForObject("SELECT LAST_INSERT_ID()",Long.class);
    }

    public Map<String,Object> comment(String video, long uid, String body, Long replyTo) {
        body = text(body,1000);
        events.limit(uid,"comments",15);
        Source src = source(video,true);
        long recipient = src.owner, root = 0;
        if (replyTo != null) {
            Post target = post(video,"comments",replyTo,true);
            root = target.root == 0 ? target.id : target.root;
            recipient = target.user;
            if (db.update("UPDATE video_post SET replies=replies+1 WHERE id=? AND removed=0",root) != 1) throw missing();
        }
        db.update("INSERT INTO video_post(video_id,user_id,kind,body,root_id,reply_to) VALUES(?,?,'comments',?,?,?)",
                video,uid,body,root,replyTo);
        long id = lastId();
        notify(uid,recipient,id,video,1,replyTo == null ? "评论了你的视频" : "回复了你的视频评论");
        events.changed(video,"comments.changed",id);
        return flags(db.queryForMap(COMMENTS+" AND p.id=?",uid,video,id));
    }

    private void notify(long from, long to, long id, String video, int type, String content) {
        if (from == to) return;
        var profile = db.queryForMap("SELECT nick_name,avatar FROM user_info WHERE user_id=?",from);
        notifications.send(NotificationMessage.builder().userId(to).senderId(from)
                .senderNickname((String)profile.get("nick_name")).senderAvatar((String)profile.get("avatar"))
                .videoId(video).type(type).targetId(id).content(content).build());
    }

    public Map<String,Object> like(String video, long uid, long id, boolean active) {
        events.limit(uid,"likes",60);
        source(video,true);
        Post target = post(video,"comments",id,true);
        var previous = db.queryForList("SELECT active FROM video_post_like WHERE post_id=? AND user_id=? FOR UPDATE",
                Boolean.class,id,uid);
        int likes = target.likes;
        if (active != (!previous.isEmpty() && previous.getFirst())) {
            db.update("""
                    INSERT INTO video_post_like(post_id,user_id,active) VALUES(?,?,?)
                    ON DUPLICATE KEY UPDATE active=?
                    """,id,uid,active,active);
            likes += active ? 1 : -1;
            db.update("UPDATE video_post SET likes=? WHERE id=?",likes,id);
            if (previous.isEmpty()) notify(uid,target.user,id,video,2,"赞了你的视频评论");
            events.changed(video,"comments.changed",id);
        }
        return Map.of("liked",active,"likes",likes);
    }

    public void pin(String video,long uid,long id,boolean active) {
        events.limit(uid,"pin",20);
        if (source(video,true).owner != uid && !access.isAdmin(uid)) throw new BusinessException(403,"仅视频作者或管理员可置顶");
        // Serialize competing pin changes on the same stable root, including previously removed rows.
        db.queryForList("SELECT id FROM video_post WHERE video_id=? AND kind='comments' AND root_id=0 ORDER BY id LIMIT 1 FOR UPDATE",video);
        if (post(video,"comments",id,true).root != 0) throw new BusinessException(400,"只可置顶一级评论");
        if (active) db.update("UPDATE video_post SET pinned=0 WHERE video_id=? AND kind='comments' AND root_id=0 AND pinned=1",video);
        db.update("UPDATE video_post SET pinned=? WHERE id=?",active,id);
        events.changed(video,"comments.changed",id);
    }

    public void remove(String video,String kind,long uid,long id) {
        events.limit(uid,"delete",30);
        source(video,true);
        Post item = post(video,kind,id,true);
        if (uid != item.user && !access.isAdmin(uid)) throw new BusinessException(403,"只能删除自己的内容");
        removeLocked(video,kind,uid,item);
    }

    private void removeLocked(String video,String kind,long uid,Post item) {
        db.update("UPDATE video_post SET removed=1,removed_by=?,pinned=0 WHERE id=?",uid,item.id);
        if (item.root != 0) db.update("UPDATE video_post SET replies=replies-1 WHERE id=?",item.root);
        db.update("""
                UPDATE video_post_report SET state='removed',reviewer_id=?,reviewed_at=NOW(3)
                WHERE post_id=? AND state='pending'
                """,uid,item.id);
        events.changed(video,kind.equals("danmaku") ? "danmaku.remove" : "comments.changed",item.id);
    }

    public void report(String video,String kind,long uid,long id,String reason) {
        reason = text(reason,300);
        events.limit(uid,"reports",10);
        source(video,true);
        post(video,kind,id,true);
        db.update("""
                INSERT INTO video_post_report(post_id,user_id,reason) VALUES(?,?,?)
                ON DUPLICATE KEY UPDATE id=id
                """,id,uid,reason);
    }

    private void admin(long uid) {
        if (!access.isAdmin(uid)) throw new BusinessException(403,"仅管理员可以处理举报");
    }

    @Transactional(readOnly=true)
    public Page reports(long uid,int page,int size) {
        admin(uid);
        int start = offset(page,size);
        long total = db.queryForObject("SELECT COUNT(*) FROM video_post_report WHERE state='pending'",Long.class);
        return new Page(db.queryForList("""
                SELECT CAST(r.id AS CHAR) AS id,CAST(r.user_id AS CHAR) AS reporterId,r.reason,
                       CAST(p.id AS CHAR) AS postId,p.video_id AS videoId,p.kind,p.body AS text,p.at_ms AS atMs,
                       CAST(p.user_id AS CHAR) AS userId,CAST(UNIX_TIMESTAMP(r.created_at)*1000 AS SIGNED) AS createdAt
                FROM video_post_report r JOIN video_post p ON p.id=r.post_id
                WHERE r.state='pending' ORDER BY r.id LIMIT ? OFFSET ?
                """,size,start),total,page,size);
    }

    public void resolve(long uid,long id,String action) {
        admin(uid);
        var rows = db.queryForList("""
                SELECT p.video_id,p.kind,p.id,p.user_id,p.root_id FROM video_post_report r
                JOIN video_post p ON p.id=r.post_id WHERE r.id=? AND r.state='pending'
                """,id);
        if (rows.isEmpty()) throw new BusinessException(409,"举报已处理或不存在");
        var row = rows.getFirst();
        long target = ((Number)row.get("id")).longValue();
        db.queryForList("SELECT id FROM video_post WHERE id=? FOR UPDATE",target);
        if (db.update("UPDATE video_post_report SET state=?,reviewer_id=?,reviewed_at=NOW(3) WHERE id=? AND state='pending'",
                action.equals("remove") ? "removed" : "dismissed",uid,id) != 1) throw new BusinessException(409,"举报已处理");
        if (action.equals("remove")) removeLocked((String)row.get("video_id"),(String)row.get("kind"),uid,
                new Post(target,((Number)row.get("user_id")).longValue(),((Number)row.get("root_id")).longValue(),0));
    }
}
