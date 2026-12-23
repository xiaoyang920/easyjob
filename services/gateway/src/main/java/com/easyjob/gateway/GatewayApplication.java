package com.easyjob.gateway;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.cloud.loadbalancer.annotation.LoadBalancerClient;
import org.springframework.cloud.loadbalancer.annotation.LoadBalancerClients;
import org.springframework.context.annotation.PropertySource;

@SpringBootApplication
@PropertySource("classpath:easyjob-nacos-defaults.properties")
@LoadBalancerClients({
        @LoadBalancerClient(name = "easyjob-auth", configuration = NacosLoadBalancerConfiguration.class),
        @LoadBalancerClient(name = "easyjob-blog", configuration = NacosLoadBalancerConfiguration.class),
        @LoadBalancerClient(name = "easyjob-media", configuration = NacosLoadBalancerConfiguration.class),
        @LoadBalancerClient(name = "easyjob-agent", configuration = NacosLoadBalancerConfiguration.class)
})
public class GatewayApplication {
    @org.springframework.context.annotation.Bean
    org.springframework.cloud.gateway.config.HttpClientCustomizer disableTransportRetry() {
        // Reactor Netty also has a transport-level retry; disable it for mutations.
        return client -> client.disableRetry(true);
    }
    public static void main(String[] args) { SpringApplication.run(GatewayApplication.class, args); }
}
