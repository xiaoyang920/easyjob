-- Standalone pilot sessions use NULL article/revision IDs. Bound sessions stay
-- unsupported until all revision writers implement the same locking protocol.
CREATE TABLE IF NOT EXISTS article_collab_session (
  session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
  article_id BIGINT NULL,
  revision_id BIGINT NULL,
  owner_id BIGINT NOT NULL,
  state VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',
  schema_version INT NOT NULL,
  head_version BIGINT NOT NULL DEFAULT 0,
  batch_seq BIGINT NOT NULL DEFAULT 0,
  snapshot_doc_json MEDIUMTEXT NOT NULL,
  snapshot_doc_hash CHAR(64) NOT NULL,
  updated_at TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  active_article_id BIGINT GENERATED ALWAYS AS (IF(state='CLOSED', NULL, article_id)) STORED,
  UNIQUE KEY uk_active_article(active_article_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS article_collab_member (
  session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  user_id BIGINT NOT NULL,
  member_role ENUM('OWNER','EDITOR','VIEWER') NOT NULL,
  revoked_at TIMESTAMP(3) NULL,
  PRIMARY KEY(session_id,user_id),
  FOREIGN KEY(session_id) REFERENCES article_collab_session(session_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS article_collab_op (
  session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  batch_seq BIGINT NOT NULL,
  base_version BIGINT NOT NULL,
  version BIGINT NOT NULL,
  user_id BIGINT NOT NULL,
  client_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  op_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  request_hash CHAR(64) NOT NULL,
  steps_json MEDIUMTEXT NOT NULL,
  doc_hash CHAR(64) NOT NULL,
  created_at TIMESTAMP(3) DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY(session_id,batch_seq),
  UNIQUE KEY uk_op(session_id,user_id,client_id,op_id),
  UNIQUE KEY uk_base(session_id,base_version),
  FOREIGN KEY(session_id) REFERENCES article_collab_session(session_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
