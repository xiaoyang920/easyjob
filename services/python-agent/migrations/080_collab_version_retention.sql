-- Treat all historical rows as named so an upgrade never prunes existing versions.
ALTER TABLE article_collab_version ADD COLUMN automatic BOOLEAN NOT NULL DEFAULT FALSE;
