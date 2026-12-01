package com.easyjob.index;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.support.StaticListableBeanFactory;
import org.springframework.http.HttpMethod;
import org.springframework.http.MediaType;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestClient;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.isA;
import static org.mockito.Mockito.doReturn;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.spy;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.header;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.method;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.requestTo;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withNoContent;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;

class BlogIndexDiscoveryTests {
    private static final String KEY = "search-index-test-key-32-characters";

    @Test
    void preservesServiceKeyAndJobAcknowledgementAtDiscoveredEndpoint() {
        var endpoints = mock(NacosBlogEndpoints.class);
        when(endpoints.endpoint()).thenReturn("http://127.0.0.1:8081", "http://127.0.0.1:8085");
        var builder = mockableBuilder();
        var business = MockRestServiceServer.bindTo(builder).build();
        business.expect(requestTo("http://127.0.0.1:8081/internal/search-index/articles/7/counts"))
                .andExpect(header("X-Search-Index-Key", KEY))
                .andRespond(withSuccess("{\"published\":true,\"likes\":2,\"collects\":3}", MediaType.APPLICATION_JSON));
        business.expect(requestTo("http://127.0.0.1:8085/internal/search-index/jobs/job-7/complete?articleId=7"))
                .andExpect(method(HttpMethod.POST)).andExpect(header("X-Search-Index-Key", KEY))
                .andRespond(withNoContent());
        var client = blogClient(builder, endpoints);
        assertThat(client.counts(7).likes()).isEqualTo(2);
        client.complete("job-7", 7);
        business.verify();
    }

    @Test
    void doesNotUseDirectUrlWhenTheRegistryHasNoHealthyInstance() {
        var endpoints = mock(NacosBlogEndpoints.class);
        when(endpoints.endpoint()).thenThrow(new IndexingException("No healthy Blog instance"));
        var client = blogClient(RestClient.builder(), endpoints);
        assertThatThrownBy(() -> client.counts(7)).isInstanceOf(IndexingException.class);
    }

    @Test
    void usesConfiguredDirectUrlWhenDiscoveryIsDisabled() {
        var builder = mockableBuilder();
        var business = MockRestServiceServer.bindTo(builder).build();
        business.expect(requestTo("http://direct-blog:8080/internal/search-index/ready"))
                .andExpect(header("X-Search-Index-Key", KEY)).andRespond(withNoContent());
        blogClient(builder, null).checkReady();
        business.verify();
    }

    private static BlogIndexClient blogClient(RestClient.Builder builder, NacosBlogEndpoints endpoints) {
        var factory = new StaticListableBeanFactory();
        if (endpoints != null) factory.addBean("nacos", endpoints);
        return new BlogIndexClient(builder, "http://direct-blog:8080", KEY,
                factory.getBeanProvider(NacosBlogEndpoints.class));
    }

    private static RestClient.Builder mockableBuilder() {
        var builder = spy(RestClient.builder());
        doReturn(builder).when(builder).requestFactory(isA(SimpleClientHttpRequestFactory.class));
        return builder;
    }
}
