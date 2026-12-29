package com.easyjob.media.model;

public record VideoReview(String id, String authorId, String title, String topic, String summary,
                          double duration, boolean hls, String reviewStatus, String publicationStatus, long reviewVersion,
                          Long submittedAt, Long reviewedAt, String reviewerId, String reviewReason, @com.fasterxml.jackson.annotation.JsonIgnore String tagsJson) {
    public java.util.List<String> getTags() { return VideoTags.read(tagsJson); }
}
