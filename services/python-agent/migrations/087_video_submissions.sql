ALTER TABLE media_item ADD COLUMN video_draft JSON DEFAULT NULL;
ALTER TABLE media_item ADD COLUMN video_tags JSON DEFAULT NULL;
ALTER TABLE media_item ADD COLUMN edit_version BIGINT NOT NULL DEFAULT 0;
ALTER TABLE media_item ADD COLUMN video_updated_at BIGINT DEFAULT NULL;
UPDATE media_item SET video_updated_at=1000*COALESCE(reviewed_at,submitted_at,published_at,created), edit_version=review_version WHERE video_title IS NOT NULL AND video_updated_at IS NULL;
CREATE INDEX media_author_work ON media_item(owner_id,video_updated_at,id);
CREATE OR REPLACE SQL SECURITY DEFINER VIEW video_workspace AS
SELECT id,owner_id,status AS media_status,edit_version,review_version,video_updated_at,
       video_title AS submitted_title,video_summary AS submitted_summary,
       IF(video_draft IS NULL,video_title,video_draft->>'$.title') AS work_title,
       IF(video_draft IS NULL,video_summary,video_draft->>'$.summary') AS work_summary,
       video_draft IS NOT NULL AS has_draft,
       CASE review_status WHEN 'pending' THEN 1 WHEN 'approved' THEN 2 WHEN 'rejected' THEN 3 ELSE 4 END AS review_state,
       submitted_at,reviewed_at,published_at,review_reason
FROM media_item
WHERE status!='deleted' AND video_updated_at IS NOT NULL
      AND (video_draft IS NOT NULL OR video_title IS NOT NULL);
