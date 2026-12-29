ALTER TABLE article_revision ADD COLUMN collab_session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL;
ALTER TABLE article_collab_session ADD COLUMN revision_lock_version BIGINT NULL;
