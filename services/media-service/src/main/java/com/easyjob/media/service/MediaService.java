package com.easyjob.media.service;

import com.easyjob.media.model.MediaItem;
import com.easyjob.media.model.MediaOverview;
import java.io.IOException;
import java.io.InputStream;
import java.util.List;

public interface MediaService {
    int CHUNK_BYTES = 4 * 1024 * 1024;
    int TICKET_SECONDS = 1800;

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
