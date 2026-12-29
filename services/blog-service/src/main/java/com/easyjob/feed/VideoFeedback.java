package com.easyjob.feed;

import com.easyjob.exception.BusinessException;
import com.easyjob.mapper.RecommendationFeedbackMapper;
import lombok.RequiredArgsConstructor;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import java.util.*;

@Service
@RequiredArgsConstructor
class VideoFeedback {
    private final JdbcTemplate db;
    private final RecommendationFeedbackMapper feedback;

    private long user(Long uid) {
        if (uid == null) throw new BusinessException(401,"请先登录");
        return uid;
    }

    List<Map<String,Object>> list(Long uid) {
        return db.queryForList("""
                SELECT f.video_id id, f.kind, v.video_title title,CAST(f.target_author_id AS CHAR) authorId,
                       UNIX_TIMESTAMP(f.created_at)*1000 createdAt
                FROM video_recommendation_feedback f LEFT JOIN feed_public_video v ON v.id=f.video_id
                WHERE f.user_id=? ORDER BY f.created_at DESC, f.video_id LIMIT 200
                """,user(uid));
    }

    @Transactional
    public void save(Long uid, String id, String kind) {
        if (kind == null || !Set.of("hide_author","not_interested").contains(kind))
            throw new BusinessException(400,"推荐反馈无效");
        if (feedback.lockActiveUser(user(uid)).isEmpty()) throw new BusinessException(403,"账号不可用");
        if (db.queryForObject("SELECT COUNT(*) FROM video_recommendation_feedback WHERE user_id=? AND video_id<>?",
                Integer.class,uid,id) >= 200) throw new BusinessException(400,"最多保留200条视频推荐反馈");
        long owner = db.query("SELECT owner_id FROM feed_public_video WHERE id=?",
                (rs,n) -> rs.getLong(1),id).stream().findFirst().orElseThrow(() -> new BusinessException(404,"视频不可用"));
        db.update("""
                INSERT INTO video_recommendation_feedback(user_id,video_id,target_author_id,kind)
                VALUES (?,?,?,?) ON DUPLICATE KEY UPDATE kind=?,target_author_id=?,created_at=NOW(3)
                """,uid,id,owner,kind,kind,owner);
    }

    void remove(Long uid, String id) {
        db.update("DELETE FROM video_recommendation_feedback WHERE user_id=? AND video_id=?",user(uid),id);
    }
}
