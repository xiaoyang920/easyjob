ALTER TABLE media_item ADD COLUMN attempts INT NOT NULL DEFAULT 0;
ALTER TABLE media_item ADD COLUMN progress INT NOT NULL DEFAULT 0;
ALTER TABLE media_item ADD COLUMN hls BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE media_item ADD COLUMN stored_bytes BIGINT NOT NULL DEFAULT 0;
ALTER TABLE media_item ADD COLUMN retry_at BIGINT NOT NULL DEFAULT 0;
ALTER TABLE media_item ADD COLUMN retryable BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE media_item ADD COLUMN dead_pending BOOLEAN NOT NULL DEFAULT FALSE;
CREATE INDEX media_dead ON media_item (dead_pending,status);
UPDATE media_item SET stored_bytes=received, progress=IF(status='ready',100,0)
WHERE status IN ('uploading','queued','processing','ready') AND stored_bytes=0;
