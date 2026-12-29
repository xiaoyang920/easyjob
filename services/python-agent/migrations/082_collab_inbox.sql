-- Only used by the opt-in leased document sequencer. No ticket survives as an ACK.
CREATE TABLE IF NOT EXISTS article_collab_inbox (
  ticket BIGINT AUTO_INCREMENT PRIMARY KEY,
  session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  source_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  user_id BIGINT NOT NULL,
  client_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  op_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  base_version BIGINT NOT NULL,
  steps_json MEDIUMTEXT NOT NULL,
  allow_map BOOLEAN NOT NULL,
  rejected BOOLEAN NOT NULL DEFAULT FALSE,
  expires_at DATETIME(3) NOT NULL,
  UNIQUE KEY uk_inbox_request(session_id,user_id,client_id,op_id),
  INDEX ix_inbox_order(session_id,base_version,ticket),
  INDEX ix_inbox_source(source_id,ticket),
  INDEX ix_inbox_expiry(expires_at)
) ENGINE=InnoDB;
ALTER TABLE article_collab_op ADD COLUMN submitted_hash CHAR(64) NULL;
ALTER TABLE article_collab_op ADD COLUMN processor_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL;
