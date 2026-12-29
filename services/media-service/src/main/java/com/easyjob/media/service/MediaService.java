package com.easyjob.media.service;

import com.easyjob.media.model.MediaItem;
import com.easyjob.media.model.VideoSubmission;
import com.easyjob.media.model.VideoReview;
import com.easyjob.media.model.ChannelVideo;
import com.easyjob.media.model.MediaOverview;
import java.io.IOException;
import java.io.InputStream;
import java.util.List;

public interface MediaService {
    java.util.Set<String> TOPICS = java.util.Set.of("后端", "AI", "前端", "运维", "开发", "设计", "教程", "生活", "其他");
    int CHUNK_BYTES = 4 * 1024 * 1024;
    int COVER_MAX_BYTES = 5 * 1024 * 1024;
    int TICKET_SECONDS = 1800;

    record Publication(String title, String topic, String summary) {}
    record VideoPage(List<ChannelVideo> items, boolean more, Long total, String source) {}
    record ReviewPage(List<VideoReview> items, boolean more) {}
    record Decision(long version, String action, String reason) {}
    VideoPage videos(String q, String topic, String sort, int page, Long authorId, String relatedTo);
    VideoReview reviewDetail(String id);
    ReviewPage reviews(String status, int page);
    void decide(long adminId, String id, Decision decision);
    String reviewTicket(String id, long version);
    ChannelVideo video(String id);
    void viewVideo(String id, Long viewer);
    void publish(long owner, String id, Publication data);
    void unpublish(long owner, String id);
    VideoSubmission updateCover(long owner, String id, byte[] imageBytes, long version) throws IOException;

    record Playback(String key, String mime, long size) {}

    record Dashboard(MediaOverview overview, List<MediaItem> tasks, long count, String storage) {}
    Dashboard dashboard(String status, int page);
    void retry(String id);

    List<MediaItem> list(long owner);
    MediaItem create(long owner, String name, long size);
    MediaItem detail(long owner, String id);
    MediaItem append(long owner, String id, long offset, byte[] data, String digest) throws IOException;
    void delete(long owner, String id);
    String authorize(long owner, String id);
    Playback playback(String id, String ticket, String part) throws IOException;
    InputStream open(Playback file, long offset, long length) throws IOException;
}
