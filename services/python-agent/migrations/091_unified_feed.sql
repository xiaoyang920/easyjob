CREATE OR REPLACE SQL SECURITY DEFINER VIEW feed_public_video AS
SELECT id, owner_id, video_title, video_topic, video_summary, video_tags,
       published_at, video_views, duration, hls, review_version
FROM media_item
WHERE status='ready' AND kind='video' AND review_status='approved' AND published_at IS NOT NULL;

CREATE TABLE IF NOT EXISTS video_recommendation_feedback (
    user_id BIGINT NOT NULL,
    video_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    target_author_id BIGINT NOT NULL,
    kind VARCHAR(20) NOT NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (user_id,video_id),
    INDEX feedback_author (user_id,kind,target_author_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE INDEX video_post_profile ON video_post(user_id,removed,created_at,video_id);
