package com.easyjob.media.service.impl;

import com.easyjob.media.mapper.MediaMapper;
import com.easyjob.media.model.MediaHashes;
import com.easyjob.media.model.MediaItem;
import com.easyjob.media.model.VideoSubmission;
import com.easyjob.media.model.ChannelVideo;
import com.easyjob.media.service.MediaService;
import com.easyjob.media.service.VideoSearch;
import com.easyjob.media.service.VideoSubmissions;
import com.easyjob.media.storage.MediaStorage;
import java.awt.Color;
import java.awt.Graphics2D;
import java.awt.RenderingHints;
import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.time.Duration;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.Iterator;
import java.util.List;
import java.util.UUID;
import java.util.Set;
import javax.imageio.IIOImage;
import javax.imageio.ImageIO;
import javax.imageio.ImageWriteParam;
import javax.imageio.ImageWriter;
import javax.imageio.stream.ImageOutputStream;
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
    private final VideoSearch search;
    private final VideoSubmissions submissions;

    public MediaServiceImpl(MediaMapper mapper, MediaStorage storage, StringRedisTemplate redis, VideoSearch search,
                            VideoSubmissions submissions, @Value("${media.storage}") String storageType) {
        this.storageType = storageType;
        this.submissions = submissions;
        this.mapper = mapper;
        this.storage = storage;
        this.redis = redis;
        this.search = search;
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

    private static final int PAGE_SIZE = 20;

    @Override
    public VideoPage videos(String q, String topic, String sort, int page, Long authorId, String relatedTo) {
        q = q.strip();
        if (sort.isEmpty()) sort = !q.isEmpty() ? "relevance" : authorId != null ? "latest" : "recommend";
        if (page < 1 || page > 10000 || q.length() > 100 || (!topic.isEmpty() && !TOPICS.contains(topic))
                || (authorId != null && authorId <= 0)
                || (relatedTo != null && (authorId != null || !relatedTo.matches("[0-9a-f]{32}") || !q.isEmpty() || !sort.equals("recommend")))
                || !Set.of("latest", "popular", "recommend", "relevance").contains(sort))
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "视频筛选条件无效");
        int offset = (page - 1) * PAGE_SIZE;
        if (!q.isEmpty()) {
            var result = search.query(q, topic, authorId, sort, offset, PAGE_SIZE + 1);
            if (result != null) {
                // Never return ES source fields. Check publication and submitted revision in MySQL.
                var matches = result.hits();
                List<ChannelVideo> rows = matches.isEmpty() ? List.of()
                        : mapper.videos("", topic, sort, 0, PAGE_SIZE + 1, authorId, null, matches);
                if (rows.size() == matches.size())
                    return new VideoPage(rows.stream().limit(PAGE_SIZE)
                            .map(row -> row.matchedAt(result.starts().get(row.id()))).toList(), rows.size() > PAGE_SIZE,
                            result.total(), "elasticsearch");
            }
        }
        var related = relatedTo == null ? null : video(relatedTo);
        if (q.isEmpty() && authorId == null && "recommend".equals(sort)) {
            var result = search.recommend(topic, related, offset, PAGE_SIZE + 1);
            if (result != null && !result.hits().isEmpty()) {
                var rows = mapper.videos("", topic, sort, 0, PAGE_SIZE + 1, null, related, result.hits());
                // A stale/deleted hit changes the page boundary. Recompute the whole page in SQL.
                if (rows.size() == result.hits().size()) {
                    return new VideoPage(spreadAuthors(rows), rows.size() > PAGE_SIZE, null, "elasticsearch");
                }
            }
        }
        var rows = mapper.videos(q, topic, sort, offset, PAGE_SIZE + 1, authorId, related, null);
        Long total = authorId == null ? null : mapper.countVideos(authorId, topic, q);
        return new VideoPage(rows.stream().limit(PAGE_SIZE).toList(), rows.size() > PAGE_SIZE, total, "mysql");
    }

    // Only reorder within this page. Never promote the lookahead row or change the next offset.
    private static List<ChannelVideo> spreadAuthors(List<ChannelVideo> rows) {
        var page = new ArrayList<>(rows.subList(0, Math.min(PAGE_SIZE, rows.size())));
        for (int i = 1; i < page.size(); i++) {
            String previous = page.get(i - 1).authorId();
            int next = i;
            while (next < page.size() && previous.equals(page.get(next).authorId())) next++;
            if (next > i && next < page.size()) page.add(i, page.remove(next));
        }
        return page;
    }

    @Override
    public com.easyjob.media.model.VideoReview reviewDetail(String id) {
        var row = mapper.reviewDetail(id);
        if (row == null) throw unavailable();
        return row;
    }

    @Override
    public ReviewPage reviews(String status, int page) {
        if (!Set.of("pending", "approved", "rejected").contains(status) || page < 1 || page > 10000)
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "审核筛选条件无效");
        var rows = mapper.reviews(status, (page - 1) * PAGE_SIZE);
        return new ReviewPage(rows.stream().limit(PAGE_SIZE).toList(), rows.size() > PAGE_SIZE);
    }

    @Override
    public void decide(long adminId, String id, Decision decision) {
        String reason = decision.reason() == null ? "" : decision.reason().strip();
        String action = decision.action();
        if (decision.version() < 1 || action == null || !Set.of("approve", "reject", "remove").contains(action)
                || reason.length() > 300 || (!"approve".equals(action) && reason.isBlank()))
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "请检查审核操作、版本和原因");
        if (mapper.decide(adminId, id, decision.version(), action, reason) == 0)
            throw new ResponseStatusException(HttpStatus.CONFLICT, "稿件或审核状态已变更，请刷新后重新审核");
    }

    @Override
    public String reviewTicket(String id, long version) {
        var item = mapper.playable(id);
        if (item == null || !"pending".equals(item.reviewStatus) || version != item.reviewVersion)
            throw new ResponseStatusException(HttpStatus.CONFLICT, "该版本已不在待审队列");
        return issueTicket("review:" + id + ":" + version);
    }

    private ResponseStatusException unavailable() {
        return new ResponseStatusException(HttpStatus.NOT_FOUND, "视频未公开或已移除");
    }

    @Override
    public ChannelVideo video(String id) {
        var video = mapper.video(id);
        if (video == null) throw unavailable();
        return video;
    }

    // One member per video. Keep a bounded, expiring signal even for very active accounts.
    private static final org.springframework.data.redis.core.script.DefaultRedisScript<Long> WATCH =
            new org.springframework.data.redis.core.script.DefaultRedisScript<>("""
                redis.call('ZADD',KEYS[1],ARGV[1],ARGV[2])
                redis.call('ZREMRANGEBYSCORE',KEYS[1],'-inf',ARGV[1]-2592000)
                redis.call('ZREMRANGEBYRANK',KEYS[1],0,-201)
                return redis.call('EXPIRE',KEYS[1],2592000)
                """, Long.class);

    @Override
    public void viewVideo(String id, Long viewer) {
        if (mapper.viewVideo(id) == 0) throw unavailable();
        if (viewer == null) return;
        try {
            redis.execute(WATCH, List.of("feed:watched:" + viewer),
                    Long.toString(java.time.Instant.now().getEpochSecond()), id);
        } catch (org.springframework.dao.DataAccessException unavailable) {
            org.slf4j.LoggerFactory.getLogger(MediaServiceImpl.class).warn("Video history unavailable, play counted");
        }
    }

    @Override
    public void publish(long owner, String id, Publication data) {
        String title = data.title() == null ? "" : data.title().strip();
        String summary = data.summary() == null ? "" : data.summary().strip();
        if (title.isBlank() || title.length() > 100 || summary.length() > 600
                || data.topic() == null || !TOPICS.contains(data.topic()))
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "请检查标题、分类和简介");
        if (mapper.publication(owner, id, title, data.topic(), summary) == 0) {
            MediaItem item = mapper.find(owner, id, false);
            if (item != null && "video".equals(item.kind) && "ready".equals(item.status))
                throw new ResponseStatusException(HttpStatus.CONFLICT, "该视频有未提交的草稿，请在创作中心送审");
            throw unavailable();
        }
    }

    @Override
    public void unpublish(long owner, String id) {
        if (mapper.publication(owner, id, null, null, null) == 0) throw unavailable();
    }

    @Override
    @Transactional(rollbackFor = IOException.class)
    public VideoSubmission updateCover(long owner, String id, byte[] imageBytes, long version) throws IOException {
        MediaItem item = require(owner, id, true);
        if (item.editVersion != version)
            throw new ResponseStatusException(HttpStatus.CONFLICT, "视频已更新，请重新加载");
        if (item.publishedAt != null || "pending".equals(item.reviewStatus))
            throw new ResponseStatusException(HttpStatus.CONFLICT, "请先撤回视频，再更换封面并重新送审");
        if (!"video".equals(item.kind) || !"ready".equals(item.status)
                || item.jobToken == null || item.jobToken.isBlank()) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "仅支持为已就绪的视频设置封面");
        }
        if (imageBytes == null || imageBytes.length == 0 || imageBytes.length > COVER_MAX_BYTES) {
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "封面图片大小无效");
        }
        BufferedImage source = ImageIO.read(new ByteArrayInputStream(imageBytes));
        if (source == null || source.getWidth() < 16 || source.getHeight() < 16
                || source.getWidth() > 4096 || source.getHeight() > 4096
                || (long) source.getWidth() * source.getHeight() > 16_777_216L) {
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "不支持的图片格式或分辨率，请上传 JPG/PNG 封面");
        }
        int targetW = source.getWidth();
        int targetH = source.getHeight();
        int maxSide = 1280;
        if (targetW > maxSide || targetH > maxSide) {
            double scale = Math.min((double) maxSide / targetW, (double) maxSide / targetH);
            targetW = Math.max(16, (int) Math.round(targetW * scale));
            targetH = Math.max(16, (int) Math.round(targetH * scale));
        }
        BufferedImage rgb = new BufferedImage(targetW, targetH, BufferedImage.TYPE_INT_RGB);
        Graphics2D g = rgb.createGraphics();
        try {
            g.setColor(Color.BLACK);
            g.fillRect(0, 0, targetW, targetH);
            g.setRenderingHint(RenderingHints.KEY_INTERPOLATION, RenderingHints.VALUE_INTERPOLATION_BICUBIC);
            g.setRenderingHint(RenderingHints.KEY_RENDERING, RenderingHints.VALUE_RENDER_QUALITY);
            g.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
            g.drawImage(source, 0, 0, targetW, targetH, null);
        } finally {
            g.dispose();
        }
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        Iterator<ImageWriter> writers = ImageIO.getImageWritersByFormatName("jpg");
        if (!writers.hasNext()) {
            throw new IOException("JPG 编码器不可用");
        }
        ImageWriter writer = writers.next();
        try (ImageOutputStream ios = ImageIO.createImageOutputStream(out)) {
            writer.setOutput(ios);
            ImageWriteParam param = writer.getDefaultWriteParam();
            if (param.canWriteCompressed()) {
                param.setCompressionMode(ImageWriteParam.MODE_EXPLICIT);
                param.setCompressionQuality(0.88f);
            }
            writer.write(null, new IIOImage(rgb, null, null), param);
        } finally {
            writer.dispose();
        }
        byte[] jpeg = out.toByteArray();
        if (jpeg.length == 0) {
            throw new IOException("生成封面失败");
        }
        String key = item.id + "/" + item.jobToken + "/cover.jpg";
        if (mapper.coverChanged(owner, id) != 1)
            throw new ResponseStatusException(HttpStatus.CONFLICT, "视频已更新，请重新加载");
        VideoSubmission updated = submissions.detail(owner, id);
        storage.put(key, new ByteArrayInputStream(jpeg), jpeg.length);
        return updated;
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
        return issueTicket(item.id);
    }

    private String issueTicket(String permission) {
        byte[] random = new byte[32];
        RANDOM.nextBytes(random);
        String ticket = HexFormat.of().formatHex(random);
        redis.opsForValue().set(ticketKey(ticket), permission, Duration.ofSeconds(TICKET_SECONDS));
        return ticket;
    }

    @Override
    public Playback playback(String id, String ticket, String part) throws IOException {
        ResponseStatusException denied = new ResponseStatusException(HttpStatus.FORBIDDEN, "播放授权无效或已过期，请重新打开");
        // Recheck publication on every playlist, segment, poster and range request.
        MediaItem item = mapper.playable(id);
        if (item == null) throw denied;
        boolean published = "video".equals(item.kind) && item.publishedAt != null && "approved".equals(item.reviewStatus);
        if (!published) {
            if (ticket == null || !ticket.matches("[a-f0-9]{64}")) throw denied;
            String permission = redis.opsForValue().get(ticketKey(ticket));
            boolean reviewing = "pending".equals(item.reviewStatus)
                    && ("review:" + id + ":" + item.reviewVersion).equals(permission);
            if (!id.equals(permission) && !reviewing) throw denied;
        }
        boolean cover = "cover".equals(part);
        if (cover && !"video".equals(item.kind)) {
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
