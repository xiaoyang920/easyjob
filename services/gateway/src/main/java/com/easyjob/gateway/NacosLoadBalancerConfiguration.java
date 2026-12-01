package com.easyjob.gateway;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.cloud.client.ServiceInstance;
import org.springframework.cloud.loadbalancer.core.ServiceInstanceListSupplier;
import org.springframework.cloud.loadbalancer.support.LoadBalancerClientFactory;
import org.springframework.context.annotation.Bean;
import org.springframework.core.env.Environment;
import reactor.core.publisher.Flux;

import java.util.List;

class NacosLoadBalancerConfiguration {
    @Bean
    @ConditionalOnProperty(name = "spring.cloud.nacos.discovery.enabled", havingValue = "true")
    ServiceInstanceListSupplier nacosServiceInstances(Environment environment, NacosGatewayMembership membership) {
        String service = environment.getRequiredProperty(LoadBalancerClientFactory.PROPERTY_NAME);
        return new ServiceInstanceListSupplier() {
            @Override
            public String getServiceId() {
                return service;
            }

            @Override
            public Flux<List<ServiceInstance>> get() {
                return Flux.defer(() -> Flux.just(membership.peers(service)));
            }
        };
    }
}
