ALTER TABLE media_item ADD COLUMN ai_status VARCHAR(12) NOT NULL DEFAULT 'queued';
ALTER TABLE media_item ADD COLUMN ai_result JSON DEFAULT NULL;
ALTER TABLE media_item ADD COLUMN ai_attempts INT NOT NULL DEFAULT 0;
ALTER TABLE media_item ADD COLUMN ai_token CHAR(32) CHARACTER SET ascii DEFAULT NULL;
ALTER TABLE media_item ADD COLUMN ai_next BIGINT NOT NULL DEFAULT 0;
CREATE INDEX media_analysis_jobs ON media_item(status,kind,ai_status,ai_next,seq);
