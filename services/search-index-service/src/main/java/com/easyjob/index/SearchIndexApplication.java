package com.easyjob.index;

import co.elastic.clients.elasticsearch.ElasticsearchClient;
import co.elastic.clients.json.jackson.JacksonJsonpMapper;
import co.elastic.clients.transport.rest_client.RestClientTransport;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.easyjob.agent.component.EsVectorStore;
import org.elasticsearch.client.RestClient;
import org.springframework.amqp.support.converter.Jackson2JsonMessageConverter;
import org.springframework.beans.factory.InitializingBean;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.autoconfigure.elasticsearch.ReactiveElasticsearchClientAutoConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.PropertySource;
import org.mybatis.spring.annotation.MapperScan;

import java.util.TimeZone;

// Indexing and Actuator use the REST client with the deployed Elasticsearch version.
@SpringBootApplication(scanBasePackages = "com.easyjob", exclude = ReactiveElasticsearchClientAutoConfiguration.class)
@PropertySource("classpath:easyjob-nacos-defaults.properties")
@MapperScan("com.easyjob.mapper")
public class SearchIndexApplication {
    public static void main(String[] args) {
        TimeZone.setDefault(TimeZone.getTimeZone("Asia/Shanghai"));
        SpringApplication.run(SearchIndexApplication.class, args);
    }

    @Bean
    InitializingBean initializeVectorIndex(EsVectorStore vectors, BlogIndexClient blog, ArticleTitlePinyinBackfill pinyin) {
        return () -> {
            blog.checkReady();
            pinyin.ensureMapping();
            vectors.initIndex();
        };
    }

    @Bean
    Jackson2JsonMessageConverter indexMessageConverter() {
        return new Jackson2JsonMessageConverter();
    }

    @Bean
    ElasticsearchClient elasticsearchClient(RestClient restClient, ObjectMapper json) {
        return new ElasticsearchClient(new RestClientTransport(restClient, new JacksonJsonpMapper(json.copy())));
    }
}
