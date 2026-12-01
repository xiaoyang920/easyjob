package com.easyjob.gateway;

import org.junit.jupiter.api.Test;
import org.springframework.cloud.client.DefaultServiceInstance;
import org.springframework.cloud.client.ServiceInstance;
import org.springframework.cloud.loadbalancer.support.LoadBalancerClientFactory;
import org.springframework.mock.env.MockEnvironment;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

class NacosLoadBalancerConfigurationTests {
    @Test
    void readsCurrentMembershipForEveryLoadBalancerLookup() {
        String service = "easyjob-blog";
        var membership = mock(NacosGatewayMembership.class);
        var environment = new MockEnvironment().withProperty(LoadBalancerClientFactory.PROPERTY_NAME, service);
        var supplier = new NacosLoadBalancerConfiguration().nacosServiceInstances(environment, membership);
        List<ServiceInstance> peers = List.of(new DefaultServiceInstance("blog-1", service, "127.0.0.1", 8080, false));
        when(membership.peers(service)).thenReturn(peers).thenReturn(List.of());

        var lookup = supplier.get();
        assertEquals(service, supplier.getServiceId());
        assertEquals(peers, lookup.blockFirst());
        assertEquals(List.of(), lookup.blockFirst());
    }
}
