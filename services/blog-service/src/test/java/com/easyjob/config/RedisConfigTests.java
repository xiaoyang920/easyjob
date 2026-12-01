package com.easyjob.config;

import com.easyjob.vo.TagVO;
import com.easyjob.vo.UserSpaceVO;
import org.junit.jupiter.api.Test;
import org.springframework.data.redis.connection.RedisConnectionFactory;
import org.springframework.data.redis.serializer.RedisSerializer;
import org.springframework.data.redis.serializer.SerializationException;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.Mockito.mock;

class RedisConfigTests {
    @Test
    @SuppressWarnings("unchecked")
    void existingCacheValuesRoundTripAndUnexpectedTypesAreRejected() {
        var factory = mock(RedisConnectionFactory.class);
        var serializer = (RedisSerializer<Object>) new RedisConfig<>().redisTemplate(factory).getValueSerializer();
        var profile = new UserSpaceVO();
        profile.setUserId(9L);
        var tag = new TagVO();
        tag.setTagName("Java");

        for (Object value : List.of(profile, new ArrayList<>(List.of(tag)), List.of(tag), 42, 42L, "code")) {
            assertEquals(value, serializer.deserialize(serializer.serialize(value)));
        }

        byte[] unexpected = "[\"java.util.TreeMap\",{\"hello\":\"world\"}]".getBytes(StandardCharsets.UTF_8);
        assertThrows(SerializationException.class, () -> serializer.deserialize(unexpected));
    }
}
