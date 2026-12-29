package com.easyjob.feed;

import com.easyjob.mapper.UserTagPreferenceMapper;
import com.easyjob.service.ArticlePreferenceService;
import com.alibaba.fastjson2.JSON;
import lombok.extern.slf4j.Slf4j;
import org.springframework.dao.DataAccessException;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Component;
import java.util.*;

@Component
@Slf4j
class FeedProfile {
    record Signals(FeedRanker ranker, Set<String> seenVideos) {}
    private final NamedParameterJdbcTemplate db;
    private final StringRedisTemplate redis;
    private final ArticlePreferenceService preferences;
    private final UserTagPreferenceMapper tags;

    FeedProfile(JdbcTemplate jdbc, StringRedisTemplate redis, ArticlePreferenceService preferences, UserTagPreferenceMapper tags) {
        this.db = new NamedParameterJdbcTemplate(jdbc);
        this.redis = redis;
        this.preferences = preferences;
        this.tags = tags;
    }

    Signals load(Long uid, long now) {
        if (uid == null) return new Signals(new FeedRanker(List.of(), List.of()), Set.of());
        var learned = new LinkedHashSet<String>();
        var top = tags.selectTopTagIds(uid, 8);
        if (!top.isEmpty()) learned.addAll(db.queryForList("SELECT tag_name FROM article_tag WHERE tag_id IN (:ids) ORDER BY tag_id",
                Map.of("ids", top), String.class));

        Set<String> seen = new HashSet<>();
        Map<String,Long> recent = new LinkedHashMap<>();
        try {
            var history = redis.opsForZSet().reverseRangeByScoreWithScores("feed:watched:" + uid, now - 30*86400, now, 0, 200);
            if (history != null) for (var item : history) {
                String id = item.getValue();
                if (id == null || !id.matches("[a-f0-9]{32}") || item.getScore() == null) continue;
                long time = item.getScore().longValue();
                if (time >= now - 7*86400) seen.add(id);
                if (recent.size() < 60) recent.put(id, time);
            }
        } catch (DataAccessException unavailable) {
            log.warn("Video history unavailable, using other feed signals");
        }

        // One vote per video and signal, regardless of repeated plays or comment volume.
        var activity = new HashMap<String,Double>();
        recent.forEach((id,time) -> activity.put(id, 1.0 / (1 + (now-time)/604800.0)));
        db.query("""
                SELECT video_id, MAX(UNIX_TIMESTAMP(created_at)) AS ts FROM video_post
                WHERE user_id=:uid AND removed=0 AND created_at>=NOW()-INTERVAL 30 DAY
                GROUP BY video_id ORDER BY ts DESC,video_id LIMIT 40
                """,Map.of("uid",uid), (rs,n) -> {
            activity.merge(rs.getString(1), 3.0 / (1 + Math.max(0,now-rs.getLong(2))/604800.0), Double::sum);
            return true;
        });
        if (!activity.isEmpty()) {
            var weights = new TreeMap<String,Double>(String.CASE_INSENSITIVE_ORDER);
            db.query("""
                    SELECT id, video_tags, video_topic FROM feed_public_video WHERE id IN (:ids)
                    """,Map.of("ids",activity.keySet()), (rs,n) -> {
                double weight = activity.get(rs.getString(1));
                String raw = rs.getString(2);
                if (raw != null) for (String tag : new HashSet<>(JSON.parseArray(raw,String.class)))
                    weights.merge(tag,weight,Double::sum);
                String topic = rs.getString(3);
                if (topic != null && !topic.equals("其他")) weights.merge(topic,weight * 0.5,Double::sum);
                return true;
            });
            weights.entrySet().stream().sorted(Map.Entry.<String,Double>comparingByValue().reversed())
                    .limit(8).forEach(e -> learned.add(e.getKey()));
        }
        return new Signals(new FeedRanker(preferences.topics(uid), learned), seen);
    }
}
