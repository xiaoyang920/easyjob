package com.easyjob.discovery;

import com.alibaba.nacos.api.exception.NacosException;
import com.alibaba.nacos.api.naming.NamingService;
import com.alibaba.nacos.api.naming.listener.EventListener;
import com.alibaba.nacos.api.naming.listener.NamingEvent;
import com.alibaba.nacos.api.naming.pojo.Instance;
import com.alibaba.nacos.client.naming.backups.FailoverDataSource;
import com.alibaba.nacos.common.spi.NacosServiceLoader;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.time.Duration;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.LongSupplier;
import java.util.function.Supplier;

public final class NacosInstanceSnapshot implements AutoCloseable {
    private static final Logger LOG = LoggerFactory.getLogger(NacosInstanceSnapshot.class);
    private static final long MAX_AGE = Duration.ofSeconds(30).toNanos();

    public record Peer(String host, int port, Map<String, String> metadata) {
        public String address(int endpointPort) {
            return (host.contains(":") ? "[" + host + "]" : host) + ":" + endpointPort;
        }
    }

    private record Snapshot(List<Peer> peers, long observedAt) {}

    private final Supplier<NamingService> manager;
    private final String service;
    private final String group;
    private final LongSupplier clock;
    private final AtomicReference<Snapshot> snapshot = new AtomicReference<>(new Snapshot(List.of(), 0));
    private final EventListener listener;
    private volatile NamingService subscription;

    public NacosInstanceSnapshot(Supplier<NamingService> manager, String service, String group) {
        this(manager, service, group, System::nanoTime);
    }

    NacosInstanceSnapshot(Supplier<NamingService> manager, String service, String group, LongSupplier clock) {
        var failover = NacosServiceLoader.load(FailoverDataSource.class).iterator();
        if (!failover.hasNext() || !(failover.next() instanceof DisabledNacosFailoverDataSource)) {
            throw new IllegalStateException("Nacos disk failover must be disabled for authoritative discovery");
        }
        this.manager = manager;
        this.service = service;
        this.group = group;
        this.clock = clock;
        this.listener = event -> {
            if (event instanceof NamingEvent change && change.getInstances() != null) {
                snapshot.set(new Snapshot(peers(change.getInstances()), clock.getAsLong()));
            }
        };
    }

    public void refresh() {
        try {
            NamingService naming = manager.get();
            if (subscription != naming) {
                // The SDK records listeners and reconnect work before sending the request.
                subscription = naming;
                try {
                    naming.subscribe(service, group, listener);
                } catch (NacosException unavailable) {
                    LOG.debug("Nacos subscription unavailable for {}", service);
                }
            }
            Snapshot beforeQuery = snapshot.get();
            List<Instance> instances = naming.selectInstances(service, group, true, false);
            if (instances != null) {
                snapshot.compareAndSet(beforeQuery, new Snapshot(peers(instances), clock.getAsLong()));
            }
        } catch (NacosException | RuntimeException unavailable) {
            LOG.debug("Nacos discovery failed for {} ({})", service, unavailable.getClass().getSimpleName());
        }
    }

    public List<Peer> healthyPeers() {
        Snapshot current = snapshot.get();
        return clock.getAsLong() - current.observedAt() <= MAX_AGE ? current.peers() : List.of();
    }

    private static List<Peer> peers(List<Instance> instances) {
        return instances.stream().filter(Objects::nonNull)
                .filter(instance -> instance.isHealthy() && instance.isEnabled() && instance.getWeight() > 0)
                .filter(instance -> instance.getIp() != null && instance.getIp().matches("[a-zA-Z0-9.:-]+")
                        && instance.getPort() > 0 && instance.getPort() <= 65535)
                .map(instance -> new Peer(instance.getIp(), instance.getPort(), metadata(instance.getMetadata())))
                .distinct().toList();
    }

    private static Map<String, String> metadata(Map<String, String> values) {
        if (values == null) return Map.of();
        Map<String, String> valid = new HashMap<>();
        values.forEach((key, value) -> {
            if (key != null && value != null) valid.put(key, value);
        });
        return Map.copyOf(valid);
    }

    @Override
    public void close() {
        NamingService naming = subscription;
        subscription = null;
        if (naming != null) {
            try {
                naming.unsubscribe(service, group, listener);
            } catch (NacosException | RuntimeException unavailable) {
                LOG.debug("Nacos subscription unavailable during shutdown for {}", service);
            }
        }
    }
}
