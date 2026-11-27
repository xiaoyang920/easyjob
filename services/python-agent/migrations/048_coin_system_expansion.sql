ALTER TABLE article_info ADD COLUMN coin_count INT NOT NULL DEFAULT 0 COMMENT '获投硬币总数' AFTER collect_count;

ALTER TABLE coin_ledger ADD COLUMN balance_after INT NULL COMMENT '变动后可用余额' AFTER delta;
ALTER TABLE coin_ledger ADD COLUMN ref_type VARCHAR(24) NULL COMMENT '关联对象类型：ARTICLE / TASK / PRODUCT / ORDER' AFTER business_type;
ALTER TABLE coin_ledger ADD COLUMN ref_id VARCHAR(64) NULL COMMENT '关联对象ID' AFTER ref_type;
ALTER TABLE coin_ledger ADD COLUMN remark VARCHAR(120) NULL COMMENT '面向用户展示的变动说明' AFTER ref_id;
CREATE INDEX ix_coin_owner_created ON coin_ledger (user_id, created_at DESC, ledger_id DESC);

CREATE TABLE IF NOT EXISTS coin_task_claim (
    claim_id BIGINT NOT NULL AUTO_INCREMENT,
    user_id BIGINT NOT NULL,
    task_code VARCHAR(32) NOT NULL COMMENT '任务编码',
    period_key VARCHAR(64) NOT NULL COMMENT '日任务为YYYY-MM-DD，一次性为ONCE，文章级为ARTICLE:{id}',
    reward_coins INT NOT NULL,
    ledger_order_id CHAR(36) NOT NULL COMMENT '关联 coin_ledger.order_id',
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (claim_id),
    UNIQUE KEY uq_user_task_period (user_id, task_code, period_key),
    KEY ix_coin_claim_user_created (user_id, created_at DESC)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci COMMENT='硬币任务领取记录';

CREATE TABLE IF NOT EXISTS user_checkin_stat (
    user_id BIGINT NOT NULL,
    last_checkin_date DATE NOT NULL COMMENT '最近签到日期（Asia/Shanghai）',
    current_streak INT NOT NULL DEFAULT 1 COMMENT '当前连续签到天数',
    longest_streak INT NOT NULL DEFAULT 1 COMMENT '历史最长连签天数',
    total_days INT NOT NULL DEFAULT 1 COMMENT '累计签到天数',
    updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci COMMENT='用户签到统计';

CREATE TABLE IF NOT EXISTS user_coin_income_pool (
    user_id BIGINT NOT NULL,
    pending_received_coins INT NOT NULL DEFAULT 0 COMMENT '待结算的获投硬币计数（每满5枚结算1枚，销毁4枚）',
    total_received_coins BIGINT NOT NULL DEFAULT 0 COMMENT '历史累计获投硬币总数',
    total_settled_coins BIGINT NOT NULL DEFAULT 0 COMMENT '历史通过投币结算入账的硬币总数',
    updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci COMMENT='作者文章获投硬币分成结算池';
