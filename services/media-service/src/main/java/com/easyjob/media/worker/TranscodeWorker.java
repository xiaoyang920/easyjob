package com.easyjob.media.worker;

import com.easyjob.media.mapper.MediaMapper;
import com.easyjob.media.model.MediaHashes;
import com.easyjob.media.model.MediaItem;
import com.easyjob.media.service.MediaService;
import com.easyjob.media.storage.MediaStorage;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.HashMap;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.amqp.core.Queue;
import org.springframework.amqp.rabbit.annotation.RabbitListener;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.util.FileSystemUtils;

@Component
public class TranscodeWorker {
    private static final Logger LOG = LoggerFactory.getLogger(TranscodeWorker.class);
    private final MediaMapper mapper;
    private final MediaStorage storage;
    private final FfmpegTranscoder ffmpeg;
    private final RabbitTemplate rabbit;
    private final String queue;
    private final Map<String, String> running = new ConcurrentHashMap<>();

    public TranscodeWorker(MediaMapper mapper, MediaStorage storage, FfmpegTranscoder ffmpeg,
                           RabbitTemplate rabbit, @Value("${media.queue}") String queue) {
        this.mapper = mapper;
        this.storage = storage;
        this.ffmpeg = ffmpeg;
        this.rabbit = rabbit;
        this.queue = queue;
    }

    @Bean
    public Queue transcodeQueue() {
        return new Queue(queue, true);
    }

    @Bean
    public Queue deadLetterQueue() {
        return new Queue(queue + ".dead", true, false, false,
                Map.of("x-message-ttl", 604800000, "x-max-length", 10000));
    }

    // SQL is the durable outbox. Only acknowledge an entry after the broker confirms it.
    @Scheduled(fixedDelay = 3000)
    public void publishFailures() {
        for (MediaItem item : mapper.deadLetters()) {
            Map<String, Object> notice = new HashMap<>();
            notice.put("id", item.id);
            notice.put("attempts", item.attempts);
            notice.put("reason", item.error);
            rabbit.invoke(channel -> {
                channel.convertAndSend(queue + ".dead", notice, message -> {
                    message.getMessageProperties().setMessageId(item.jobToken);
                    return message;
                });
                channel.waitForConfirmsOrDie(5000);
                return true;
            });
            mapper.published(item.id, item.jobToken);
        }
    }

    @Scheduled(fixedDelay = 1000)
    public void dispatch() {
        for (MediaItem expired : mapper.expired()) {
            if (mapper.fail(expired.id, expired.jobToken, "转码进程中断", true, true) == 1
                    && expired.jobToken != null && expired.jobToken.matches("[a-f0-9]{32}")) {
                try {
                    storage.removeTree(expired.id + "/" + expired.jobToken);
                } catch (IOException failure) {
                    LOG.warn("Cannot clean expired output for {}", expired.id, failure);
                }
            }
        }
        for (String id : mapper.due()) {
            if (mapper.schedule(id) == 1) {
                rabbit.convertAndSend(queue, id);
            }
        }
    }

    @Scheduled(fixedDelay = 30000)
    public void heartbeat() {
        running.forEach(mapper::renew);
    }

    @RabbitListener(queues = "${media.queue}")
    public void process(String id) throws IOException, InterruptedException {
        String token = UUID.randomUUID().toString().replace("-", "");
        if (!id.matches("[0-9a-f]{32}") || mapper.claim(id, token) != 1) {
            return;
        }
        running.put(id, token);
        Path dir = null;
        try {
            MediaItem job = mapper.job(id, token);
            if (job == null) {
                return;
            }
            dir = Files.createTempDirectory("easyjob-media-");
            assemble(job, dir.resolve("source"));
            mapper.progress(id, token, 8);
            FfmpegTranscoder.Output output;
            try {
                output = ffmpeg.transcode(dir, percent -> mapper.progress(id, token, percent));
            } catch (FfmpegTranscoder.InvalidSource invalid) {
                LOG.warn("Transcode failed for {}: {}", id, invalid.getMessage());
                mapper.fail(id, token, invalid.getMessage(), false, false);
                return;
            }
            // A late worker must never overwrite a replacement worker's published files.
            String prefix = id + "/" + token;
            long bytes = 0;
            int uploaded = 0;
            for (String file : output.files()) {
                if (mapper.progress(id, token, 82 + 17 * uploaded / output.files().size()) != 1) {
                    storage.removeTree(prefix);
                    return;
                }
                storage.putFile(prefix + "/" + file, dir.resolve(file));
                bytes += Files.size(dir.resolve(file));
                uploaded++;
            }
            if (mapper.finish(id, token, output.kind(), output.duration(), bytes) == 0) {
                storage.removeTree(prefix);
            }
        } catch (IOException failure) {
            LOG.warn("Media I/O failed for {}", id, failure);
            mapper.fail(id, token, "媒体读取、转码或存储失败", true, false);
            storage.removeTree(id + "/" + token);
        } catch (InterruptedException interrupted) {
            mapper.fail(id, token, "转码任务中断", true, false);
            Thread.currentThread().interrupt();
            throw interrupted;
        } finally {
            running.remove(id, token);
            if (dir != null) {
                FileSystemUtils.deleteRecursively(dir);
            }
        }
    }

    private void assemble(MediaItem job, Path file) throws IOException {
        List<String> hashes = MediaHashes.read(job.hashJson);
        long remaining = job.size;
        try (OutputStream output = Files.newOutputStream(file)) {
            for (int i = 0; i < hashes.size(); i++) {
                int length = (int) Math.min(remaining, MediaService.CHUNK_BYTES);
                try (InputStream source = storage.open(job.id + "/parts/" + i, 0, length)) {
                    byte[] bytes = source.readNBytes(length);
                    if (bytes.length != length || !MediaHashes.digest(bytes).equals(hashes.get(i))) {
                        throw new IOException("分片内容不匹配");
                    }
                    output.write(bytes);
                    remaining -= length;
                }
            }
        }
        if (remaining != 0) {
            throw new IOException("上传内容不完整");
        }
    }

    @Scheduled(fixedDelay = 3000)
    public void cleanup() {
        for (MediaItem item : mapper.pendingCleanup()) {
            try {
                storage.removeTree("deleted".equals(item.status) ? item.id : item.id + "/parts");
                mapper.cleaned(item.id, item.status);
            } catch (IOException failure) {
                LOG.warn("Media cleanup deferred for {}", item.id, failure);
            }
        }
    }
}
