package com.easyjob.agent.rpc;

import com.alibaba.cloud.nacos.NacosDiscoveryProperties;
import com.alibaba.cloud.nacos.NacosServiceManager;
import com.alibaba.nacos.api.NacosFactory;
import com.alibaba.nacos.api.PropertyKeyConst;
import com.alibaba.nacos.api.naming.NamingService;
import com.alibaba.nacos.api.naming.listener.EventListener;
import com.alibaba.nacos.api.naming.listener.NamingEvent;
import com.alibaba.nacos.api.naming.pojo.Instance;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.mockito.ArgumentCaptor;

import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.UUID;
import java.util.function.BooleanSupplier;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class NacosPeerDiscoveryTests {
    @Test
    @EnabledIfEnvironmentVariable(named = "EASYJOB_NACOS_LIVE_TEST", matches = "1")
    void realRegistryPushesRegistrationAndEmptyMembershipWithoutAnotherQuery() throws Exception {
        var config = new Properties();
        config.setProperty(PropertyKeyConst.SERVER_ADDR, "127.0.0.1:8848");
        config.setProperty(PropertyKeyConst.NAMESPACE, "public");
        config.setProperty(PropertyKeyConst.USERNAME, "nacos");
        config.setProperty(PropertyKeyConst.PASSWORD, System.getenv("EASYJOB_NACOS_PASSWORD"));
        config.setProperty(PropertyKeyConst.NAMING_LOAD_CACHE_AT_START, "false");
        config.setProperty(PropertyKeyConst.NAMING_PUSH_EMPTY_PROTECTION, "false");
        String group = "test-" + UUID.randomUUID();
        NamingService subscriber = NacosFactory.createNamingService(config);
        NamingService publisher = NacosFactory.createNamingService(config);
        var manager = mock(NacosServiceManager.class);
        when(manager.getNamingService()).thenReturn(subscriber);
        var properties = new NacosDiscoveryProperties();
        properties.setGroup(group);
        var discovery = new NacosPeerDiscovery(manager, properties);
        var agent = new Instance();
        agent.setIp("127.0.0.1");
        agent.setPort(18000);
        agent.setMetadata(Map.of("rpc_port", "50051"));
        try {
            publisher.registerInstance("easyjob-agent", group, agent);
            discovery.refresh();
            assertEquals(List.of("127.0.0.1:50051"), discovery.healthyTargets());
            publisher.deregisterInstance("easyjob-agent", group, agent);
            await(() -> discovery.healthyTargets().isEmpty());
            publisher.registerInstance("easyjob-agent", group, agent);
            await(() -> discovery.healthyTargets().equals(List.of("127.0.0.1:50051")));
        } finally {
            discovery.close();
            subscriber.shutDown();
            publisher.shutDown();
        }
    }

    private static void await(BooleanSupplier delivered) throws InterruptedException {
        for (int attempt = 0; attempt < 40 && !delivered.getAsBoolean(); attempt++) {
            Thread.sleep(100);
        }
        assertTrue(delivered.getAsBoolean(), "Expected a server push before the next reconciliation");
    }

    @Test
    void emptyPushWithdrawsTargetAndBeatsAnOlderInFlightQuery() throws Exception {
        var manager = mock(NacosServiceManager.class);
        var naming = mock(NamingService.class);
        when(manager.getNamingService()).thenReturn(naming);
        var properties = new NacosDiscoveryProperties();
        properties.setGroup("EASYJOB");
        var discovery = new NacosPeerDiscovery(manager, properties);
        var agent = new Instance();
        agent.setIp("127.0.0.1");
        agent.setMetadata(Map.of("rpc_port", "50051"));
        agent.setPort(18000);
        when(naming.selectInstances("easyjob-agent", "EASYJOB", true, false)).thenReturn(List.of(agent));

        discovery.refresh();
        assertEquals(List.of("127.0.0.1:50051"), discovery.healthyTargets());
        var listener = ArgumentCaptor.forClass(EventListener.class);
        verify(naming).subscribe(eq("easyjob-agent"), eq("EASYJOB"), listener.capture());
        when(naming.selectInstances("easyjob-agent", "EASYJOB", true, false)).thenAnswer(call -> {
            listener.getValue().onEvent(new NamingEvent("easyjob-agent", List.of()));
            assertEquals(List.of(), discovery.healthyTargets());
            return List.of(agent);
        });

        discovery.refresh();
        assertEquals(List.of(), discovery.healthyTargets());
        discovery.close();
        verify(naming).unsubscribe("easyjob-agent", "EASYJOB", listener.getValue());
    }
}
