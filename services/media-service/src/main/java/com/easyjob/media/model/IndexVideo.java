package com.easyjob.media.model;

// A hidden revision carries only the ID and version, never unpublished metadata.
public record IndexVideo(String id, long revision, String authorId, String title, String topic,
                         String summary, Long publishedAt, long views, String tagsJson, String cuesJson) {
    // Analysis may finish after publication. A late metadata-only write must not erase its cues.
    public long indexVersion() { return revision * 2 + (cuesJson == null ? 0 : 1); }
}
