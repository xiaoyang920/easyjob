CREATE OR REPLACE SQL SECURITY DEFINER VIEW video_interaction_source AS
SELECT id, owner_id, duration, video_title
FROM media_item
WHERE status='ready' AND kind='video' AND review_status='approved' AND published_at IS NOT NULL;

CREATE TABLE IF NOT EXISTS video_post (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    video_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    kind VARCHAR(8) NOT NULL,
    user_id BIGINT NOT NULL,
    body VARCHAR(1000) NOT NULL,
    root_id BIGINT NOT NULL DEFAULT 0,
    reply_to BIGINT NULL,
    at_ms INT NULL,
    color CHAR(7) NULL,
    likes INT NOT NULL DEFAULT 0,
    replies INT NOT NULL DEFAULT 0,
    pinned BOOLEAN NOT NULL DEFAULT FALSE,
    removed BOOLEAN NOT NULL DEFAULT FALSE,
    removed_by BIGINT NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    INDEX latest(video_id,kind,root_id,removed,pinned,id),
    INDEX hot(video_id,kind,root_id,removed,pinned,likes,id),
    INDEX timeline(video_id,kind,removed,at_ms,id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS video_post_like (
    post_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    active BOOLEAN NOT NULL,
    PRIMARY KEY(post_id,user_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS video_post_report (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    post_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    reason VARCHAR(300) NOT NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    state VARCHAR(10) NOT NULL DEFAULT 'pending',
    reviewer_id BIGINT NULL,
    reviewed_at DATETIME(3) NULL,
    UNIQUE KEY reporter(post_id,user_id),
    INDEX queue(state,id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

ALTER TABLE notification ADD COLUMN video_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NULL;
