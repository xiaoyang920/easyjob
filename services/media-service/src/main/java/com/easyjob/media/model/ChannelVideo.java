package com.easyjob.media.model;

/** Public projection. Never expose original filenames, storage keys or upload metadata. */
public record ChannelVideo(String id, String title, String topic, String summary, long publishedAt,
                           long views, double duration, boolean hls, String authorId, @com.fasterxml.jackson.annotation.JsonIgnore String tagsJson,
                           Double matchStartSec) {
    public ChannelVideo matchedAt(Double start) {
        return start == null ? this : new ChannelVideo(id, title, topic, summary, publishedAt, views, duration,
                hls, authorId, tagsJson, start);
    }
    public java.util.List<String> getTags() { return VideoTags.read(tagsJson); }
    private String content(String part) {
        return "/api/media/" + id + "/content/" + part;
    }

    public String getCoverUrl() { return content("cover"); }
    public String getStreamUrl() { return content("stream"); }
    public String getPlaybackUrl() { return hls ? content("master.m3u8") : getStreamUrl(); }
}
