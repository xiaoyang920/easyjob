ALTER TABLE excel_export_job ADD COLUMN report_code VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL;
ALTER TABLE excel_export_job ADD COLUMN report_version INT UNSIGNED NULL;
ALTER TABLE excel_export_job ADD COLUMN request_params_json JSON NULL;
ALTER TABLE excel_export_job ADD COLUMN params_hash BINARY(32) NULL;
ALTER TABLE excel_export_job ADD COLUMN params_json JSON NULL;
ALTER TABLE excel_export_job ADD COLUMN retention_days SMALLINT UNSIGNED NOT NULL DEFAULT 0;
ALTER TABLE excel_export_job ADD COLUMN expires_at DATETIME(6) NULL;
ALTER TABLE excel_export_job ADD COLUMN purged_at DATETIME(6) NULL;
UPDATE excel_export_job
SET report_code = 'community-daily', report_version = 1,
    request_params_json = JSON_OBJECT('days', days, 'source', source),
    params_hash = UNHEX(SHA2(CONCAT('{"days":', days, ',"source":"', source, '"}'), 256)),
    params_json = JSON_OBJECT('from', CAST(from_day AS CHAR), 'to', CAST(to_day AS CHAR), 'source', source)
WHERE report_code IS NULL;
ALTER TABLE excel_export_job
    MODIFY report_code VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    MODIFY report_version INT UNSIGNED NOT NULL,
    MODIFY request_params_json JSON NOT NULL,
    MODIFY params_hash BINARY(32) NOT NULL,
    MODIFY params_json JSON NOT NULL,
    MODIFY row_count INT UNSIGNED NULL,
    MODIFY days SMALLINT UNSIGNED NULL,
    MODIFY source VARCHAR(16) NULL,
    MODIFY from_day DATE NULL,
    MODIFY to_day DATE NULL;
CREATE INDEX idx_excel_expiry ON excel_export_job (purged_at, expires_at);
