package com.easyjob.feed;

import com.alibaba.fastjson2.JSON;
import com.easyjob.service.ArticleAccessService.Reader;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Repository;
import java.util.*;

@Repository
class FeedStore {
    private final NamedParameterJdbcTemplate db;
    FeedStore(JdbcTemplate jdbc) { this.db = new NamedParameterJdbcTemplate(jdbc); }

    private static final String ARTICLES = """
            SELECT CAST(a.article_id AS CHAR) articleId, CAST(a.user_id AS CHAR) userId, a.title, a.summary,
                   CAST(a.category_id AS CHAR) categoryId, a.cover_image coverImage, a.required_level requiredLevel,
                   u.nick_name authorName,u.avatar authorAvatar, a.view_count viewCount, a.like_count likeCount,
                   a.collect_count collectCount,a.comment_count commentCount,a.coin_count coinCount,
                   UNIX_TIMESTAMP(a.publish_time) published,
                   (SELECT JSON_ARRAYAGG(JSON_OBJECT('tagId',CAST(t.tag_id AS CHAR),'tagName',t.tag_name))
                    FROM article_tag_relation r JOIN article_tag t ON t.tag_id=r.tag_id WHERE r.article_id=a.article_id) labels,
                   EXISTS(SELECT 1 FROM user_action h WHERE h.user_id=:uid AND h.article_id=a.article_id
                          AND h.action_type=7 AND h.action_time >= NOW()-INTERVAL 7 DAY) seen
            FROM article_info a LEFT JOIN user_info u ON u.user_id=a.user_id
            WHERE a.deleted=0 AND a.status=1 AND a.publish_time IS NOT NULL
              AND (a.required_level<=:level OR :admin OR a.user_id=:uid)
              AND NOT EXISTS(SELECT 1 FROM recommendation_feedback f WHERE f.user_id=:uid
                    AND f.article_id=a.article_id AND f.kind='not_interested')
            """;
    private static final String VIDEOS = """
            SELECT v.id, CAST(v.owner_id AS CHAR) authorId, v.video_title title, v.video_summary summary,
                   v.video_topic topic, v.video_tags labels, v.video_views views, v.published_at published,
                   v.hls, v.duration,u.nick_name authorName,u.avatar authorAvatar,v.review_version revision,
                   (SELECT COUNT(*) FROM video_post p WHERE p.video_id=v.id AND p.kind='comments' AND p.removed=0) commentCount
            FROM feed_public_video v LEFT JOIN user_info u ON u.user_id=v.owner_id
            WHERE NOT EXISTS(SELECT 1 FROM video_recommendation_feedback f WHERE f.user_id=:uid
                    AND f.video_id=v.id AND f.kind='not_interested')
            """;

    private String hidden(String author) {
        return """
                AND NOT EXISTS(SELECT 1 FROM recommendation_feedback h WHERE h.user_id=:uid
                    AND h.kind='hide_author' AND h.target_author_id=%s)
                AND NOT EXISTS(SELECT 1 FROM video_recommendation_feedback h WHERE h.user_id=:uid
                    AND h.kind='hide_author' AND h.target_author_id=%s)
                """.formatted(author,author);
    }

    List<FeedRanker.Card> load(String kind, Long uid, Reader reader, Set<String> watched, Map<String,Long> hits) {
        boolean video = kind.equals("video");
        String sql = video ? VIDEOS + hidden("v.owner_id") : ARTICLES + hidden("a.user_id");
        var params = new HashMap<String,Object>();
        params.put("uid", uid);
        params.put("admin",reader.admin());
        params.put("level",reader.level());
        if (hits != null) {
            sql += video ? " AND v.id IN (:ids)" : " AND a.article_id IN (:ids)";
            params.put("ids", video ? hits.keySet() : hits.keySet().stream().map(Long::valueOf).toList());
        }
        sql += video ? " ORDER BY v.published_at DESC,v.id" : " ORDER BY a.publish_time DESC,a.article_id";
        return db.query(sql + " LIMIT " + FeedRecall.LIMIT,params,(r,n) -> {
            String id = r.getString(video ? "id" : "articleId");
            if (video && hits != null && !Objects.equals(hits.get(id), r.getLong("revision"))) return null;
            String owner = r.getString(video ? "authorId" : "userId");
            long published = r.getLong("published");
            long views = r.getLong(video ? "views" : "viewCount");
            long comments = r.getLong("commentCount");
            var fields = new LinkedHashMap<String,Object>();
            for (var name : List.of("title","summary","authorName","authorAvatar")) fields.put(name,r.getString(name));
            fields.put("publishedAt",published * 1000);
            fields.put("commentCount",comments);
            String raw = r.getString("labels");
            var labels = JSON.parseArray(raw == null ? "[]" : raw);
            fields.put("tags",labels);
            var terms = new ArrayList<String>();
            if (video) {
                labels.forEach(tag -> terms.add(tag.toString()));
                terms.add(r.getString("topic"));
                fields.put("id",id);
                fields.put("authorId",owner);
                fields.put("topic",r.getString("topic"));
                fields.put("views",views);
                fields.put("duration",r.getDouble("duration"));
                boolean hls = r.getBoolean("hls");
                fields.put("hls",hls);
                String base = "/api/media/" + id + "/content/";
                fields.put("coverUrl",base + "cover");
                fields.put("streamUrl",base + "stream");
                fields.put("playbackUrl",base + (hls ? "master.m3u8" : "stream"));
            } else {
                for (int i=0; i<labels.size(); i++) terms.add(labels.getJSONObject(i).getString("tagName"));
                for (var name : List.of("articleId","userId","categoryId","coverImage")) fields.put(name,r.getString(name));
                for (var name : List.of("viewCount","likeCount","collectCount","coinCount","requiredLevel")) fields.put(name,r.getLong(name));
                fields.put("readableNow",true);
            }
            return new FeedRanker.Card(kind,id,owner,r.getString("title"),terms,published,views,
                    video ? 0 : r.getLong("likeCount"),video ? 0 : r.getLong("collectCount"),
                    comments,video ? watched.contains(id) : r.getBoolean("seen"),fields);
        }).stream().filter(Objects::nonNull).toList();
    }
}
