CREATE TABLE IF NOT EXISTS `favorite_cache_outbox` (
  `user_id` bigint NOT NULL,
  `revision` bigint NOT NULL,
  `available_at` datetime(6) DEFAULT NULL,
  PRIMARY KEY (`user_id`),
  KEY `idx_favorite_due` (`available_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
