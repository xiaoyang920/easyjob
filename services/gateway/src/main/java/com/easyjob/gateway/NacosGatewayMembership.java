package com.easyjob.gateway;

import com.alibaba.cloud.nacos.NacosDiscoveryProperties;
import com.alibaba.cloud.nacos.NacosServiceManager;
import com.easyjob.discovery.NacosInstanceSnapshot;
import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.cloud.client.DefaultServiceInstance;
import org.springframework.cloud.client.ServiceInstance;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

@Component
@ConditionalOnProperty(name = "spring.cloud.nacos.discovery.enabled", havingValue = "true")
final class NacosGatewayMembership {
    private final ScheduledExecutorService refreshers = Executors.newScheduledThreadPool(3, runnable -> {
        Thread thread = new Thread(runnable, "nacos-gateway-membership");
        thread.setDaemon(true);
        return thread;
    });
    private final Map<String, NacosInstanceSnapshot> snapshots;

    NacosGatewayMembership(NacosServiceManager manager, NacosDiscoveryProperties properties) {
        String group = properties.getGroup();
        snapshots = Map.of(
                "easyjob-auth", new NacosInstanceSnapshot(manager::getNamingService, "easyjob-auth", group),
                "easyjob-blog", new NacosInstanceSnapshot(manager::getNamingService, "easyjob-blog", group),
                "easyjob-media", new NacosInstanceSnapshot(manager::getNamingService, "easyjob-media", group),
                "easyjob-agent", new NacosInstanceSnapshot(manager::getNamingService, "easyjob-agent", group));
    }

    @PostConstruct
    void start() {
        snapshots.values().forEach(snapshot -> refreshers.scheduleWithFixedDelay(snapshot::refresh, 0, 5, TimeUnit.SECONDS));
    }

    List<ServiceInstance> peers(String service) {
        NacosInstanceSnapshot snapshot = snapshots.get(service);
        if (snapshot == null) return List.of();
        return snapshot.healthyPeers().stream().<ServiceInstance>map(peer -> new DefaultServiceInstance(
                peer.address(peer.port()), service, peer.host(), peer.port(), false, peer.metadata())).toList();
    }

    @PreDestroy
    void stop() {
        refreshers.shutdownNow();
        snapshots.values().forEach(NacosInstanceSnapshot::close);
    }
}
