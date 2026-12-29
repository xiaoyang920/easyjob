package com.easyjob.media.model;

import java.util.List;

public record VideoSubmission(String id, long editVersion, String state, String publicationStatus, String mediaStatus, String kind, int progress,
                              Long publishedAt, String reviewReason, Long updatedAt, Fields fields) {
    public record Fields(String title, String topic, String summary, List<String> tags) {}

    /** Only for the owner. The submitted fields and the private working copy are separate. */
    public record Row(String id, String status, String kind, int progress, long editVersion, String reviewStatus, String publicationStatus,
                      Long publishedAt, String reviewReason, Long updatedAt, String title, String topic,
                      String summary, String tagsJson, String draftJson) {}
}
