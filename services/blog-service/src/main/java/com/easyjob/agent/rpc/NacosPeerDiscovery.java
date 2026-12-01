package com.easyjob.agent.rpc;

import com.alibaba.cloud.nacos.NacosDiscoveryProperties;
import com.alibaba.cloud.nacos.NacosServiceManager;
import com.easyjob.discovery.NacosInstanceSnapshot;
import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Optional;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

@Component
@ConditionalOnProperty(name = "spring.cloud.nacos.discovery.enabled", havingValue = "true")
final class NacosPeerDiscovery {
    private final NacosInstanceSnapshot snapshot;
    private final ScheduledExecutorService refresher = Executors.newSingleThreadScheduledExecutor(runnable -> {
        Thread thread = new Thread(runnable, "nacos-agent-membership");
        thread.setDaemon(true);
        return thread;
    });

    NacosPeerDiscovery(NacosServiceManager manager, NacosDiscoveryProperties properties) {
        snapshot = new NacosInstanceSnapshot(manager::getNamingService, "easyjob-agent", properties.getGroup());
    }

    @PostConstruct
    void start() {
        refresher.scheduleWithFixedDelay(this::refresh, 0, 5, TimeUnit.SECONDS);
    }

    void refresh() {
        snapshot.refresh();
    }

    List<String> healthyTargets() {
        return snapshot.healthyPeers().stream().map(NacosPeerDiscovery::rpcTarget)
                .flatMap(Optional::stream).distinct().sorted().toList();
    }

    private static Optional<String> rpcTarget(NacosInstanceSnapshot.Peer instance) {
        try {
            int port = Integer.parseInt(instance.metadata().get("rpc_port"));
            if (port > 0 && port <= 65535) {
                return Optional.of(instance.address(port));
            }
        } catch (NumberFormatException invalidPort) {
            // An HTTP-only instance is ineligible for Triple requests.
        }
        return Optional.empty();
    }

    @PreDestroy
    void close() {
        refresher.shutdownNow();
        snapshot.close();
    }
}
