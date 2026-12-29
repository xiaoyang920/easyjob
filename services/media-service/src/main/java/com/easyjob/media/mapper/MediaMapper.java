package com.easyjob.media.mapper;

import com.easyjob.media.model.MediaItem;
import com.easyjob.media.model.IndexVideo;
import com.easyjob.media.model.VideoReview;
import java.util.Map;
import com.easyjob.media.model.ChannelVideo;
import java.util.List;
import com.easyjob.media.model.MediaOverview;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

@Mapper
public interface MediaMapper {
    List<ChannelVideo> videos(@Param("q") String q, @Param("topic") String topic, @Param("sort") String sort,
            @Param("offset") int offset, @Param("limit") int limit, @Param("author") Long author,
            @Param("related") ChannelVideo related, @Param("hits") Map<String, Long> hits);
    long countVideos(@Param("author") long author, @Param("topic") String topic, @Param("q") String q);
    VideoReview reviewDetail(@Param("id") String id);
    List<VideoReview> reviews(@Param("status") String status, @Param("offset") int offset);
    int decide(@Param("admin") long admin, @Param("id") String id, @Param("version") long version,
               @Param("action") String action, @Param("reason") String reason);
    List<IndexVideo> indexBatch(@Param("limit") int limit);
    void indexed(@Param("items") List<IndexVideo> items);
    void reindexVideos();
    void purgeIndexedDeletes();
    ChannelVideo video(@Param("id") String id);
    String recommendationText(@Param("id") String id);
    int viewVideo(@Param("id") String id);
    int publication(@Param("owner") long owner, @Param("id") String id, @Param("title") String title,
                    @Param("topic") String topic, @Param("summary") String summary);
    int coverChanged(@Param("owner") long owner, @Param("id") String id);
    void ensureOwner(@Param("owner") long owner);
    boolean hasCapacity(@Param("owner") long owner, @Param("size") long size);
    void insert(@Param("owner") long owner, @Param("id") String id, @Param("name") String name, @Param("size") long size);
    List<MediaItem> list(@Param("owner") long owner);
    MediaItem find(@Param("owner") long owner, @Param("id") String id, @Param("lock") boolean lock);
    void append(@Param("id") String id, @Param("received") long received, @Param("hash") String hash);
    void markDeleted(@Param("id") String id);
    MediaItem playable(@Param("id") String id);
    List<String> due();
    int schedule(@Param("id") String id);
    int claim(@Param("id") String id, @Param("token") String token);
    MediaItem job(@Param("id") String id, @Param("token") String token);
    int renew(@Param("id") String id, @Param("token") String token);
    int progress(@Param("id") String id, @Param("token") String token, @Param("percent") int percent);
    int finish(@Param("id") String id, @Param("token") String token, @Param("kind") String kind,
               @Param("duration") double duration, @Param("bytes") long bytes);
    int fail(@Param("id") String id, @Param("token") String token, @Param("error") String error,
             @Param("retryable") boolean retryable, @Param("expired") boolean expired);
    List<MediaItem> expired();
    List<MediaItem> deadLetters();
    void published(@Param("id") String id, @Param("token") String token);
    int retry(@Param("id") String id);
    MediaOverview overview();
    List<MediaItem> tasks(@Param("status") String status, @Param("offset") int offset);
    long taskCount(@Param("status") String status);
    List<MediaItem> pendingCleanup();
    void cleaned(@Param("id") String id, @Param("status") String status);
}
