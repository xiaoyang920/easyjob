package com.easyjob.media.mapper;

import com.easyjob.media.model.MediaItem;
import java.util.List;
import com.easyjob.media.model.MediaOverview;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

@Mapper
public interface MediaMapper {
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
