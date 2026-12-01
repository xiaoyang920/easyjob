package com.easyjob.utils;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.data.redis.core.RedisTemplate;
import org.springframework.data.redis.core.ScanOptions;
import org.springframework.stereotype.Component;
import org.springframework.util.CollectionUtils;

import java.util.*;
import java.util.concurrent.TimeUnit;


@Component
public class RedisUtils {

    @Autowired
    private RedisTemplate<String, Object> redisTemplate;

    private static final Logger logger = LoggerFactory.getLogger(RedisUtils.class);

    /**
     * 删除缓存
     *
     * @param key 可以传一个值 或多个
     */
    public void delete(String... key) {
        if (key != null && key.length > 0) {
            if (key.length == 1) {
                redisTemplate.delete(key[0]);
            } else {
                redisTemplate.delete((Collection<String>) CollectionUtils.arrayToList(key));
            }
        }
    }

    public Object get(String key) {
        return key == null ? null : redisTemplate.opsForValue().get(key);
    }

    /**
     * 普通缓存放入
     *
     * @param key   键
     * @param value 值
     * @return true成功 false失败
     */
    public boolean set(String key, Object value) {
        try {
            redisTemplate.opsForValue().set(key, value);
            return true;
        } catch (Exception e) {
            logger.error("设置redisKey:{},value:{}失败", key, value);
            return false;
        }
    }

    public boolean keyExists(String key) {
        return redisTemplate.hasKey(key);
    }

    /**
     * 普通缓存放入并设置时间
     *
     * @param key   键
     * @param value 值
     * @param time 毫秒。小于等于 0 时设置为永久有效。
     * @return true成功 false 失败
     */
    public boolean setex(String key, Object value, long time) {
        try {
            if (time > 0) {
                redisTemplate.opsForValue().set(key, value, time, TimeUnit.MILLISECONDS);
            } else {
                set(key, value);
            }
            return true;
        } catch (Exception e) {
            logger.error("设置redisKey:{},value:{}失败", key, value);
            return false;
        }
    }

    public boolean expire(String key, long time) {
        try {
            if (time > 0) {
                redisTemplate.expire(key, time, TimeUnit.MILLISECONDS);
            }
            return true;
        } catch (Exception e) {
            logger.error("设置 Redis 过期时间失败", e);
            return false;
        }
    }


    public List<Object> getQueueList(String key) {
        return (List<Object>) redisTemplate.opsForList().range(key, 0, -1);
    }


    public boolean lpush(String key, Object value, Long time) {
        try {
            redisTemplate.opsForList().leftPush(key, value);
            if (time != null && time > 0) {
                expire(key, time);
            }
            return true;
        } catch (Exception e) {
            logger.error("写入 Redis 列表失败", e);
            return false;
        }
    }

    public long remove(String key, Object value) {
        try {
            Long remove = redisTemplate.opsForList().remove(key, 1, value);
            return remove;
        } catch (Exception e) {
            logger.error("从 Redis 列表移除元素失败", e);
            return 0;
        }
    }

    public boolean lpushAll(String key, List<Object> values, long time) {
        try {
            redisTemplate.opsForList().leftPushAll(key, values);
            if (time > 0) {
                expire(key, time);
            }
            return true;
        } catch (Exception e) {
            logger.error("批量写入 Redis 列表失败", e);
            return false;
        }
    }

    public Object rpop(String key) {
        try {
            return redisTemplate.opsForList().rightPop(key);
        } catch (Exception e) {
            logger.error("从 Redis 列表尾部取出元素失败", e);
            return null;
        }
    }

    public Long increment(String key) {
        Long count = redisTemplate.opsForValue().increment(key, 1);
        return count;
    }

    public Long incrementex(String key, long milliseconds) {
        Long count = redisTemplate.opsForValue().increment(key, 1);
        if (count == 1) {
            //设置过期时间1天
            expire(key, milliseconds);
        }
        return count;
    }

    public Long decrement(String key) {
        Long count = redisTemplate.opsForValue().increment(key, -1);
        if (count <= 0) {
            redisTemplate.delete(key);
        }
        logger.info("key:{},减少数量{}", key, count);
        return count;
    }


    public Set<String> getByKeyPrefix(String keyPrifix) {
        Set<String> keys = new HashSet<>();
        try (var cursor = redisTemplate.scan(ScanOptions.scanOptions().match(keyPrifix + "*").count(256).build())) {
            cursor.forEachRemaining(keys::add);
        }
        return keys;
    }


    public Map<String, Object> getBatch(String keyPrifix) {
        Set<String> keySet = getByKeyPrefix(keyPrifix);
        if (keySet.isEmpty()) return Map.of();
        List<String> keyList = new ArrayList<>(keySet);
        List<Object> keyValueList = redisTemplate.opsForValue().multiGet(keyList);
        Map<String, Object> resultMap = new HashMap<>();
        for(int i = 0; i < keyList.size(); i++) {
            resultMap.put(keyList.get(i), keyValueList.get(i));
        }
        return resultMap;
    }

    public void zaddCount(String key, Object v) {
        redisTemplate.opsForZSet().incrementScore(key, v, 1);
    }
    public List<Object> getZSetList(String key, Integer count) {
        Set<Object> topElements = redisTemplate.opsForZSet().reverseRange(key, 0, count);
        List<Object> list = new ArrayList<>(topElements);
        return list;
    }

}
