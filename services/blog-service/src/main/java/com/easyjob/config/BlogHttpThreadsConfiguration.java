package com.easyjob.config;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.autoconfigure.web.embedded.TomcatVirtualThreadsWebServerFactoryCustomizer;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration(proxyBeanMethods = false)
@ConditionalOnProperty(prefix = "easyjob.blog.http.virtual", name = "enabled", havingValue = "true", matchIfMissing = true)
public class BlogHttpThreadsConfiguration {
    @Bean
    TomcatVirtualThreadsWebServerFactoryCustomizer blogHttpVirtualThreads() {
        return new TomcatVirtualThreadsWebServerFactoryCustomizer();
    }
}
