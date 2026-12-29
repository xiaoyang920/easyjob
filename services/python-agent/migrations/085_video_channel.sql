ALTER TABLE media_item ADD COLUMN published_at BIGINT DEFAULT NULL;
ALTER TABLE media_item ADD COLUMN video_title VARCHAR(100) DEFAULT NULL;
ALTER TABLE media_item ADD COLUMN video_topic VARCHAR(16) DEFAULT NULL;
ALTER TABLE media_item ADD COLUMN video_summary VARCHAR(600) DEFAULT NULL;
ALTER TABLE media_item ADD COLUMN video_views BIGINT NOT NULL DEFAULT 0;
CREATE INDEX media_video_feed ON media_item(status,kind,published_at,seq);
