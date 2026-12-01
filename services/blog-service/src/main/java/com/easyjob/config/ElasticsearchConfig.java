package com.easyjob.config;

import co.elastic.clients.elasticsearch.ElasticsearchClient;
import co.elastic.clients.json.jackson.JacksonJsonpMapper;
import co.elastic.clients.transport.ElasticsearchTransport;
import co.elastic.clients.transport.rest_client.RestClientTransport;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.SerializationFeature;
import com.fasterxml.jackson.datatype.jsr310.JavaTimeModule;
import org.apache.http.HttpHost;
import org.apache.http.auth.AuthScope;
import org.apache.http.auth.UsernamePasswordCredentials;
import org.apache.http.impl.client.BasicCredentialsProvider;
import org.elasticsearch.client.RestClient;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.beans.factory.annotation.Value;

@Configuration
public class ElasticsearchConfig {
    @Value("${ES_HOST:localhost}") private String host;
    @Value("${ES_PORT:9200}") private int port;
    @Value("${ES_USERNAME:}") private String username;
    @Value("${ES_PASSWORD:}") private String password;

    @Bean(destroyMethod = "close")
    public RestClient elasticsearchRestClient() {
        var builder = RestClient.builder(new HttpHost(host, port, "http"))
                .setRequestConfigCallback(request -> request.setConnectTimeout(2_000)
                        .setConnectionRequestTimeout(2_000).setSocketTimeout(15_000));
        if (!username.isBlank()) {
            var credentials = new BasicCredentialsProvider();
            credentials.setCredentials(new AuthScope(host, port), new UsernamePasswordCredentials(username, password));
            builder.setHttpClientConfigCallback(client -> client.setDefaultCredentialsProvider(credentials));
        }
        return builder.build();
    }

    @Bean(destroyMethod = "")
    public ElasticsearchTransport elasticsearchTransport(RestClient restClient) {
        // Spring closes the shared REST client after both search and Actuator stop using it.
        ObjectMapper objectMapper = new ObjectMapper();
        // 注册 Java 8 时间模块
        objectMapper.registerModule(new JavaTimeModule());
        // 如果你希望在 ES 里存的是 yyyy-MM-dd HH:mm:ss 格式，而不是 ISO 格式，可以取消注释下面这行
        objectMapper.disable(SerializationFeature.WRITE_DATES_AS_TIMESTAMPS);

        return new RestClientTransport(
                restClient,new JacksonJsonpMapper(objectMapper));
    }

    @Bean
    public ElasticsearchClient elasticsearchClient(ElasticsearchTransport transport) {
        return new ElasticsearchClient(transport);
    }
}
