-- Private to one active room. Only root comments have anchors.
CREATE TABLE IF NOT EXISTS article_collab_comment (
  session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  comment_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  parent_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL,
  author_id BIGINT NOT NULL,
  mention_id BIGINT NULL,
  body VARCHAR(2000) NOT NULL,
  original_text VARCHAR(1000) NULL,
  anchor_version BIGINT NULL,
  start_pos INT NULL,
  end_pos INT NULL,
  resolved BOOLEAN NOT NULL DEFAULT FALSE,
  created_at TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY(session_id,comment_id),
  INDEX ix_comment_thread(session_id,parent_id,created_at),
  FOREIGN KEY(session_id) REFERENCES article_collab_session(session_id),
  FOREIGN KEY(session_id,parent_id) REFERENCES article_collab_comment(session_id,comment_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
