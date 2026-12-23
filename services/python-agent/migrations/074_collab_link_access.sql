ALTER TABLE article_collab_session
  ADD COLUMN share_token CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL;

ALTER TABLE article_collab_member
  ADD COLUMN via_link BOOLEAN NOT NULL DEFAULT FALSE;
