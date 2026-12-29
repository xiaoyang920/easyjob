ALTER TABLE article_collab_session ADD COLUMN head_doc_hash CHAR(64) NULL;
ALTER TABLE article_collab_session ADD COLUMN snapshot_version BIGINT NULL;
ALTER TABLE article_collab_session ADD COLUMN snapshot_batch_seq BIGINT NULL;
ALTER TABLE article_collab_session ADD COLUMN snapshot_due_at TIMESTAMP(3) NULL;
CREATE INDEX ix_collab_checkpoint ON article_collab_session(state,snapshot_due_at);

CREATE TABLE IF NOT EXISTS article_collab_version (
  session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  version BIGINT NOT NULL,
  saved_by BIGINT NOT NULL,
  title VARCHAR(80) NOT NULL,
  doc_json MEDIUMTEXT NOT NULL,
  doc_hash CHAR(64) NOT NULL,
  created_at TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY(session_id,version),
  FOREIGN KEY(session_id) REFERENCES article_collab_session(session_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
