ALTER TABLE media_item ADD COLUMN video_removed BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE media_item ADD COLUMN publication_status VARCHAR(12) GENERATED ALWAYS AS (
    CASE
        WHEN review_status='approved' AND published_at IS NOT NULL THEN 'published'
        WHEN review_status='pending' THEN 'pending'
        WHEN review_status='rejected' AND video_removed THEN 'removed'
        WHEN review_status='rejected' THEN 'rejected'
        ELSE 'private'
    END
) VIRTUAL;
CREATE OR REPLACE SQL SECURITY DEFINER VIEW video_workspace AS
SELECT id,owner_id,status AS media_status,edit_version,review_version,video_updated_at,
       video_title AS submitted_title,video_summary AS submitted_summary,
       IF(video_draft IS NULL,video_title,video_draft->>'$.title') AS work_title,
       IF(video_draft IS NULL,video_summary,video_draft->>'$.summary') AS work_summary,
       video_draft IS NOT NULL AS has_draft,
       CASE review_status WHEN 'pending' THEN 1 WHEN 'approved' THEN 2 WHEN 'rejected' THEN 3 ELSE 4 END AS review_state,
       submitted_at,reviewed_at,published_at,review_reason,publication_status
FROM media_item
WHERE status!='deleted' AND video_updated_at IS NOT NULL
      AND (video_draft IS NOT NULL OR video_title IS NOT NULL);
