package com.easyjob.media.model;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.List;

public final class VideoTags {
    private static final ObjectMapper JSON = new ObjectMapper();

    private VideoTags() {}

    public static List<String> read(String json) {
        if (json == null) return List.of();
        try {
            return List.of(JSON.readValue(json, String[].class));
        } catch (JsonProcessingException ex) {
            throw new IllegalStateException("Invalid video tags", ex);
        }
    }
}
