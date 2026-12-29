package com.easyjob.media.worker;

import com.easyjob.media.mapper.AnalysisMapper;
import com.easyjob.media.service.VideoAnalyzer;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import org.slf4j.LoggerFactory;
import org.springframework.amqp.core.Queue;
import org.springframework.amqp.rabbit.annotation.RabbitListener;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
public class VideoAnalysisWorker {
    private final AnalysisMapper mapper;
    private final RabbitTemplate rabbit;
    private final VideoAnalyzer analyzer;
    private final String queue;
    private final ConcurrentHashMap<String, String> running = new ConcurrentHashMap<>();

    public VideoAnalysisWorker(AnalysisMapper mapper, RabbitTemplate rabbit, VideoAnalyzer analyzer,
                               @Value("${media.queue}.analysis") String queue) {
        this.mapper = mapper;
        this.rabbit = rabbit;
        this.analyzer = analyzer;
        this.queue = queue;
    }

    @Bean Queue analysisQueue() { return new Queue(queue, true); }

    @Scheduled(fixedDelay = 30000)
    public void heartbeat() { running.forEach(mapper::renew); }

    // SQL retains jobs across broker outages and worker restarts, including older uploads.
    @Scheduled(fixedDelay = 3000)
    public void dispatch() {
        if (!analyzer.enabled()) return;
        mapper.expire();
        if (!running.isEmpty()) return;
        for (String id : mapper.due()) {
            if (mapper.schedule(id) == 1) {
                rabbit.convertAndSend(queue, id);
                break;
            }
        }
    }

    @RabbitListener(queues = "${media.queue}.analysis", concurrency = "1", autoStartup = "#{@videoAnalyzer.enabled()}")
    public void process(String id) {
        String token = UUID.randomUUID().toString().replace("-", "");
        if (mapper.claim(id, token) != 1) return;
        running.put(id, token);
        try {
            String source = mapper.source(id, token);
            if (source == null) throw new IllegalStateException("Missing source");
            mapper.finish(id, token, analyzer.analyze(id, source));
        } catch (VideoAnalyzer.Busy busy) {
            mapper.defer(id, token);
        } catch (Exception failure) {
            mapper.fail(id, token);
            if (failure instanceof InterruptedException) Thread.currentThread().interrupt();
            LoggerFactory.getLogger(getClass()).warn("Analysis failed on {} ({})", id, failure.getClass().getSimpleName());
        } finally {
            running.remove(id, token);
        }
    }
}
