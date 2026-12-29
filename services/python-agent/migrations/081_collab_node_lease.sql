-- One collaboration cluster per document database. Each registration has a fresh identity.
CREATE TABLE IF NOT EXISTS article_collab_node (
  instance_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
  node_name VARCHAR(64) CHARACTER SET ascii NOT NULL,
  expires_at DATETIME(3) NOT NULL,
  INDEX ix_collab_node_expiry(expires_at)
) ENGINE=InnoDB;
