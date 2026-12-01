package com.easyjob.index;

import com.alibaba.cloud.nacos.NacosDiscoveryProperties;
import com.alibaba.cloud.nacos.NacosServiceManager;
import com.easyjob.discovery.NacosInstanceSnapshot;
import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

@Component
@ConditionalOnProperty(name = "spring.cloud.nacos.discovery.enabled", havingValue = "true")
final class NacosBlogEndpoints {
    private final NacosInstanceSnapshot snapshot;
    private final AtomicInteger next = new AtomicInteger();
    private final ScheduledExecutorService refresher = Executors.newSingleThreadScheduledExecutor(runnable -> {
        Thread thread = new Thread(runnable, "nacos-search-index-membership");
        thread.setDaemon(true);
        return thread;
    });

    NacosBlogEndpoints(NacosServiceManager manager, NacosDiscoveryProperties properties) {
        snapshot = new NacosInstanceSnapshot(manager::getNamingService, "easyjob-blog", properties.getGroup());
    }

    @PostConstruct
    void start() {
        refresher.scheduleWithFixedDelay(snapshot::refresh, 0, 5, TimeUnit.SECONDS);
    }

    String endpoint() {
        var peers = snapshot.healthyPeers();
        if (peers.isEmpty()) throw new IndexingException("Nacos has no healthy easyjob-blog instance");
        var peer = peers.get(Math.floorMod(next.getAndIncrement(), peers.size()));
        return "http://" + peer.address(peer.port());
    }

    @PreDestroy
    void stop() {
        refresher.shutdownNow();
        snapshot.close();
    }
}
