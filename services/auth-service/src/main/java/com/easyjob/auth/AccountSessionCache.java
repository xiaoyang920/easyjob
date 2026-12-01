package com.easyjob.auth;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import java.util.List;
import java.util.UUID;
import java.util.function.Supplier;

@Component
final class AccountSessionCache {
    private static final Logger log = LoggerFactory.getLogger(AccountSessionCache.class);
    private static final String FENCE_LEASE_MS = "120000";
    private static final String GENERATION_TTL_MS = "300000";
    private static final String FENCE_STATE = """
            redis.replicate_commands()
            local time = redis.call('TIME')
            local now = time[1] * 1000 + math.floor(time[2] / 1000)
            local legacy = redis.call('TYPE', KEYS[2]).ok == 'set'
            if legacy then
              if redis.call('PTTL', KEYS[2]) == -1 then redis.call('PEXPIRE', KEYS[2], ARGV[3]) end
            else
              redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', now)
            end
            if redis.call('PTTL', KEYS[3]) == -1 then redis.call('PEXPIRE', KEYS[3], ARGV[2]) end
            """;
    private static final DefaultRedisScript<String> READ = new DefaultRedisScript<>(FENCE_STATE + """
            if legacy or redis.call('ZCARD', KEYS[2]) > 0 then return 'blocked' end
            local value = redis.call('GET', KEYS[1])
            if value then return 'value:' .. value end
            local generation = redis.call('GET', KEYS[3])
            if not generation then
              generation = ARGV[1]
              redis.call('SET', KEYS[3], generation, 'PX', ARGV[2])
            end
            return 'generation:' .. generation
            """, String.class);
    private static final DefaultRedisScript<Long> FILL = new DefaultRedisScript<>(FENCE_STATE + """
            if legacy or redis.call('ZCARD', KEYS[2]) > 0 or redis.call('GET', KEYS[3]) ~= ARGV[1]
            then return 0 end
            redis.call('SET', KEYS[1], ARGV[4], 'EX', 60)
            return 1
            """, Long.class);
    private static final DefaultRedisScript<Long> BEGIN = new DefaultRedisScript<>(FENCE_STATE + """
            if legacy then return 0 end
            redis.call('ZADD', KEYS[2], now + tonumber(ARGV[3]), ARGV[1])
            redis.call('PEXPIRE', KEYS[2], ARGV[3])
            redis.call('SET', KEYS[3], ARGV[1], 'PX', ARGV[2])
            redis.call('DEL', KEYS[1])
            return 1
            """, Long.class);
    private static final DefaultRedisScript<Long> BEFORE_COMMIT = new DefaultRedisScript<>(FENCE_STATE + """
            if legacy or not redis.call('ZSCORE', KEYS[2], ARGV[1]) then return 0 end
            redis.call('ZADD', KEYS[2], now + tonumber(ARGV[3]), ARGV[1])
            redis.call('PEXPIRE', KEYS[2], ARGV[3])
            return 1
            """, Long.class);
    private static final DefaultRedisScript<Long> FINISH = new DefaultRedisScript<>("""
            redis.call('DEL', KEYS[1])
            return redis.call('ZREM', KEYS[2], ARGV[1])
            """, Long.class);

    private final StringRedisTemplate redis;

    AccountSessionCache(StringRedisTemplate redis) {
        this.redis = redis;
    }

    AccountStore.SessionAccount read(long user, Supplier<AccountStore.SessionAccount> fromDatabase) {
        List<String> keys = keys(user);
        String state;
        try {
            state = redis.execute(READ, keys, UUID.randomUUID().toString(), GENERATION_TTL_MS, FENCE_LEASE_MS);
            if (state != null && state.startsWith("value:")) {
                String[] parts = state.substring(6).split(":");
                return new AccountStore.SessionAccount(Integer.parseInt(parts[0]),
                        Integer.parseInt(parts[1]), Long.parseLong(parts[2]));
            }
        } catch (RuntimeException unavailable) {
            return fromDatabase.get();
        }
        var account = fromDatabase.get();
        if (account != null && state != null && state.startsWith("generation:")) {
            try {
                redis.execute(FILL, keys, state.substring(11), GENERATION_TTL_MS, FENCE_LEASE_MS,
                        account.role() + ":" + account.status() + ":" + account.version());
            } catch (RuntimeException unavailable) {
                log.debug("Session account cache fill unavailable");
            }
        }
        return account;
    }

    void beforeAccountChange(long user) {
        if (!TransactionSynchronizationManager.isSynchronizationActive()) {
            throw new IllegalStateException("Account change requires a transaction");
        }
        List<String> keys = keys(user);
        String token = UUID.randomUUID().toString();
        requireFence(BEGIN, keys, token);
        TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
            @Override
            public void beforeCommit(boolean readOnly) {
                requireFence(BEFORE_COMMIT, keys, token);
            }

            @Override
            public void afterCompletion(int status) {
                try {
                    redis.execute(FINISH, keys, token);
                } catch (RuntimeException unavailable) {
                    // The lease expires if cleanup cannot reach Redis.
                    log.warn("Session account cache fence cleanup unavailable");
                }
            }
        });
    }

    private void requireFence(DefaultRedisScript<Long> script, List<String> keys, String token) {
        try {
            if (Long.valueOf(1).equals(redis.execute(script, keys, token, GENERATION_TTL_MS, FENCE_LEASE_MS))) return;
        } catch (RuntimeException unavailable) {
            log.debug("Session account cache fence unavailable", unavailable);
        }
        throw new AuthFailure(503, "账号安全服务暂不可用，请稍后重试");
    }

    private static List<String> keys(long user) {
        String prefix = "auth:v2:account:{" + user + "}";
        return List.of(prefix + ":state", prefix + ":changing", prefix + ":generation");
    }
}
