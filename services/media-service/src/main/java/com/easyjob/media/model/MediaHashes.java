package com.easyjob.media.model;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.List;

public final class MediaHashes {
    private static final ObjectMapper JSON = new ObjectMapper();

    private MediaHashes() {}

    public static List<String> read(String hashes) {
        try {
            return List.of(JSON.readValue(hashes, String[].class));
        } catch (JsonProcessingException invalid) {
            throw new IllegalStateException("分片元数据无效", invalid);
        }
    }

    public static String digest(byte[] bytes) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
        } catch (NoSuchAlgorithmException failure) {
            throw new IllegalStateException(failure);
        }
    }
}
