package com.easyjob.media.service.impl;

import com.easyjob.media.mapper.MediaMapper;
import com.easyjob.media.model.MediaHashes;
import com.easyjob.media.model.MediaItem;
import com.easyjob.media.service.MediaService;
import com.easyjob.media.storage.MediaStorage;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.time.Duration;
import java.util.HexFormat;
import java.util.List;
import java.util.UUID;
import java.util.Set;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

@Service
public class MediaServiceImpl implements MediaService {
    private static final SecureRandom RANDOM = new SecureRandom();
    private final MediaMapper mapper;
    private final MediaStorage storage;
    private final StringRedisTemplate redis;

    private final String storageType;

    public MediaServiceImpl(MediaMapper mapper, MediaStorage storage, StringRedisTemplate redis,
                            @Value("${media.storage}") String storageType) {
        this.storageType = storageType;
        this.mapper = mapper;
        this.storage = storage;
        this.redis = redis;
    }

    @Override
    public Dashboard dashboard(String status, int page) {
        if (!Set.of("", "queued", "uploading", "processing", "ready", "failed").contains(status)
                || page < 1 || page > 1000000) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "筛选条件或页码无效");
        }
        return new Dashboard(mapper.overview(), mapper.tasks(status, (page - 1) * 20),
                mapper.taskCount(status), storageType);
    }

    @Override
    public void retry(String id) {
        if (mapper.retry(id) != 1) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "该任务暂不可重试，请刷新列表");
        }
    }

    @Override
    public List<MediaItem> list(long owner) {
        return mapper.list(owner);
    }

    @Override
    @Transactional(isolation = Isolation.READ_COMMITTED)
    public MediaItem create(long owner, String name, long size) {
        if (name == null || name.isBlank() || name.strip().length() > 180 || size < 1 || size > 512L * 1024 * 1024) {
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "文件名或大小无效，最大支持 512 MiB");
        }
        mapper.ensureOwner(owner);
        if (!mapper.hasCapacity(owner, size)) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "媒体库已达上限，请先删除不用的文件");
        }
        String id = UUID.randomUUID().toString().replace("-", "");
        mapper.insert(owner, id, name.strip(), size);
        return require(owner, id, false);
    }

    private MediaItem require(long owner, String id, boolean lock) {
        MediaItem item = mapper.find(owner, id, lock);
        if (item == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "未找到该媒体");
        }
        return item;
    }

    @Override
    public MediaItem detail(long owner, String id) {
        MediaItem item = require(owner, id, false);
        item.hashes = MediaHashes.read(item.hashJson);
        return item;
    }

    @Override
    @Transactional(rollbackFor = IOException.class)
    public MediaItem append(long owner, String id, long offset, byte[] data, String digest) throws IOException {
        if (!MediaHashes.digest(data).equals(digest)) {
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "分片校验失败");
        }
        MediaItem item = require(owner, id, true);
        if (offset < 0 || offset >= item.size || offset % CHUNK_BYTES != 0
                || data.length != Math.min(CHUNK_BYTES, item.size - offset)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "分片范围无效");
        }
        int index = (int) (offset / CHUNK_BYTES);
        if (offset < item.received && MediaHashes.read(item.hashJson).get(index).equals(digest)) {
            return item;
        }
        if (!"uploading".equals(item.status) || offset != item.received) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "进度已变化，请重新选择文件续传");
        }
        // Only the committed prefix is visible. A retry can overwrite an uncommitted part.
        storage.put(item.id + "/parts/" + index, new ByteArrayInputStream(data), data.length);
        mapper.append(item.id, offset + data.length, digest);
        return require(owner, id, false);
    }

    @Override
    @Transactional
    public void delete(long owner, String id) {
        MediaItem item = require(owner, id, true);
        if ("processing".equals(item.status)) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "请等待转码完成后再删除");
        }
        mapper.markDeleted(item.id);
    }

    private String ticketKey(String token) {
        return "easyjob:media:ticket:" + MediaHashes.digest(token.getBytes(StandardCharsets.US_ASCII));
    }

    @Override
    public String authorize(long owner, String id) {
        MediaItem item = require(owner, id, false);
        if (!"ready".equals(item.status)) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "媒体尚未就绪");
        }
        byte[] random = new byte[32];
        RANDOM.nextBytes(random);
        String ticket = HexFormat.of().formatHex(random);
        redis.opsForValue().set(ticketKey(ticket), item.id, Duration.ofSeconds(TICKET_SECONDS));
        return ticket;
    }

    @Override
    public Playback playback(String id, String ticket, String part) throws IOException {
        ResponseStatusException denied = new ResponseStatusException(HttpStatus.FORBIDDEN, "播放授权无效或已过期，请重新打开");
        if (ticket == null || !ticket.matches("[a-f0-9]{64}") || !id.equals(redis.opsForValue().get(ticketKey(ticket)))) {
            throw denied;
        }
        MediaItem item = mapper.playable(id);
        boolean cover = "cover".equals(part);
        if (item == null || cover && !"video".equals(item.kind)) {
            throw denied;
        }
        boolean video = "video".equals(item.kind);
        if (!cover && !"stream".equals(part)) {
            if (!video || !item.hls || !part.matches("master[.]m3u8|v[0-2][.](m3u8|ts)")) {
                throw denied;
            }
            String object = item.id + "/" + item.jobToken + "/" + part;
            String mime = part.endsWith(".ts") ? "video/mp2t" : "application/vnd.apple.mpegurl";
            return new Playback(object, mime, storage.size(object));
        }
        String key = item.id + "/" + item.jobToken + "/" + (cover ? "cover.jpg" : video ? "video.mp4" : "audio.m4a");
        return new Playback(key, cover ? "image/jpeg" : video ? "video/mp4" : "audio/mp4", storage.size(key));
    }

    @Override
    public InputStream open(Playback file, long offset, long length) throws IOException {
        return storage.open(file.key(), offset, length);
    }
}
