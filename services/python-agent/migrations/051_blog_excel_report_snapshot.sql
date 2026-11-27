CREATE TABLE IF NOT EXISTS blog_excel_report_snapshot (
    job_no CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    owner_id BIGINT NOT NULL,
    report_code VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    report_version INT UNSIGNED NOT NULL,
    from_day DATE NOT NULL,
    to_day DATE NOT NULL,
    source VARCHAR(16) NOT NULL,
    captured_at DATETIME(6) NULL,
    payload_json JSON NULL,
    PRIMARY KEY (job_no)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
