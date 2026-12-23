CREATE TABLE IF NOT EXISTS media_owner (
    owner_id BIGINT NOT NULL PRIMARY KEY
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS media_item (
    seq BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE,
    owner_id BIGINT NOT NULL,
    name VARCHAR(180) NOT NULL,
    size BIGINT NOT NULL,
    received BIGINT NOT NULL DEFAULT 0,
    hashes JSON NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'uploading',
    kind VARCHAR(8),
    created BIGINT NOT NULL,
    duration DOUBLE,
    error VARCHAR(256),
    job_token CHAR(32) CHARACTER SET ascii,
    lease_until BIGINT NOT NULL DEFAULT 0,
    cleanup_pending BOOLEAN NOT NULL DEFAULT FALSE,
    INDEX media_library (owner_id,status,seq),
    INDEX media_jobs (status,lease_until,seq),
    INDEX media_cleanup (cleanup_pending,seq)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
