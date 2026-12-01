package com.easyjob.agent.rpc;

import org.springframework.beans.factory.ObjectProvider;
import org.springframework.stereotype.Component;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Comparator;
import java.util.List;

/** Selects a healthy Agent from Nacos without synchronous discovery in an RPC. */
@Component
public class ServiceCatalog {
    private final NacosPeerDiscovery discovery;

    public ServiceCatalog(ObjectProvider<NacosPeerDiscovery> discovery) {
        this.discovery = discovery.getIfAvailable();
    }

    public boolean enabled() {
        return discovery != null;
    }

    public List<String> healthyTargets() {
        return discovery == null ? List.of() : discovery.healthyTargets();
    }

    public String agentTarget(long userId) {
        return healthyTargets().stream().max(Comparator.comparingLong(endpoint -> rendezvous(userId, endpoint)))
                .orElseThrow(() -> new IllegalStateException("No healthy Agent instance"));
    }

    static long rendezvous(long userId, String endpoint) {
        try {
            byte[] hash = MessageDigest.getInstance("SHA-256")
                    .digest((userId + ":" + endpoint).getBytes(StandardCharsets.UTF_8));
            return ByteBuffer.wrap(hash).getLong() & Long.MAX_VALUE;
        } catch (NoSuchAlgorithmException unavailable) {
            throw new IllegalStateException(unavailable);
        }
    }
}
