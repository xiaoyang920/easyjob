CREATE TABLE IF NOT EXISTS excel_template_head (
    report_code VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    active_version INT UNSIGNED NOT NULL DEFAULT 1
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
INSERT IGNORE INTO excel_template_head (report_code) VALUES ('community-daily'), ('community-monthly');
CREATE TABLE IF NOT EXISTS excel_template_version (
    report_code VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    report_version INT UNSIGNED NOT NULL,
    file_name VARCHAR(160) NOT NULL,
    template_xlsx MEDIUMBLOB NOT NULL,
    bindings_json JSON NOT NULL,
    published_by BIGINT NOT NULL,
    published_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (report_code, report_version)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
