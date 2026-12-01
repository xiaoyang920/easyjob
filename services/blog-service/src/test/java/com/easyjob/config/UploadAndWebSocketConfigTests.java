package com.easyjob.config;

import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.core.env.SystemEnvironmentPropertySource;
import org.springframework.http.HttpHeaders;
import org.springframework.http.server.ServletServerHttpRequest;
import org.springframework.http.server.ServletServerHttpResponse;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.mock.web.MockServletContext;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.util.unit.DataSize;
import org.springframework.web.context.support.AnnotationConfigWebApplicationContext;
import org.springframework.web.multipart.MaxUploadSizeExceededException;
import org.springframework.web.servlet.config.annotation.EnableWebMvc;
import org.springframework.web.servlet.config.annotation.ResourceHandlerRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;
import org.springframework.web.servlet.handler.SimpleUrlHandlerMapping;
import org.springframework.web.socket.server.support.OriginHandshakeInterceptor;
import org.springframework.web.socket.server.support.WebSocketHttpRequestHandler;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.mock;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

class UploadAndWebSocketConfigTests {
    @Test
    void missingUploadReturnsHttp404() throws Exception {
        try (var context = new AnnotationConfigWebApplicationContext()) {
            context.setServletContext(new MockServletContext());
            context.register(UploadResources.class, GlobalExceptionHandler.class);
            context.refresh();

            MockMvcBuilders.webAppContextSetup(context).build()
                    .perform(get("/uploads/missing.png"))
                    .andExpect(status().isNotFound())
                    .andExpect(jsonPath("$.code").value(404));
        }
    }

    @TestConfiguration
    @EnableWebMvc
    static class UploadResources implements WebMvcConfigurer {
        @Override
        public void addResourceHandlers(ResourceHandlerRegistry registry) {
            registry.addResourceHandler("/uploads/**").addResourceLocations("classpath:/uploads/");
        }
    }

    @Test
    void uploadLimitUsesTheExceptionOrBothConfiguredLimits() {
        var handler = new GlobalExceptionHandler("15MB", "20MB");
        var request = new MockHttpServletRequest("POST", "/api/file/upload");
        var requestTooLarge = handler.handleMaxUploadSizeExceededException(new MaxUploadSizeExceededException(-1), request);
        assertEquals(400, requestTooLarge.getCode());
        assertTrue(requestTooLarge.getMessage().contains("单文件上限 15 MB，单次请求上限 20 MB"));

        var fileTooLarge = handler.handleMaxUploadSizeExceededException(
                new MaxUploadSizeExceededException(DataSize.ofKilobytes(512).toBytes()), request);
        assertTrue(fileTooLarge.getMessage().endsWith("512 KB"));
    }

    @Test
    void bothSocketsUseConfiguredBrowserOrigins() throws Exception {
        assertSocketOrigins(Map.of(), "http://127.0.0.1:3000", "https://unconfigured.example");
        assertSocketOrigins(Map.of("EASYJOB_WEBSOCKET_ALLOWED_ORIGINS", "https://blog.example, https://preview.example:8443"),
                "https://preview.example:8443", "http://127.0.0.1:3000");
    }

    private void assertSocketOrigins(Map<String, Object> env, String allowed, String blocked) throws Exception {
        try (var context = new AnnotationConfigWebApplicationContext()) {
            context.setServletContext(new MockServletContext());
            context.getEnvironment().getPropertySources().replace("systemEnvironment", new SystemEnvironmentPropertySource("testEnv", env));
            context.addBeanFactoryPostProcessor(beans -> {
                beans.registerSingleton("chatHandler", mock(ChatWebSocketHandler.class));
                beans.registerSingleton("articleHandler", mock(ArticleWebSocketHandler.class));
                beans.registerSingleton("chatHandshake", mock(ChatHandshakeInterceptor.class));
                beans.registerSingleton("articleHandshake", mock(ArticleHandshakeInterceptor.class));
            });
            context.register(WebSocketConfig.class);
            context.refresh();

            var mapping = context.getBean("webSocketHandlerMapping", SimpleUrlHandlerMapping.class);
            for (String path : List.of("/ws/chat", "/ws/article")) {
                var handler = (WebSocketHttpRequestHandler) mapping.getHandlerMap().get(path);
                var originCheck = handler.getHandshakeInterceptors().stream()
                        .filter(OriginHandshakeInterceptor.class::isInstance).findFirst().orElseThrow();
                assertTrue(acceptsOrigin(handler, (OriginHandshakeInterceptor) originCheck, path, allowed));
                assertFalse(acceptsOrigin(handler, (OriginHandshakeInterceptor) originCheck, path, blocked));
            }
        }
    }

    private boolean acceptsOrigin(WebSocketHttpRequestHandler handler, OriginHandshakeInterceptor originCheck,
                                  String path, String origin) throws Exception {
        var request = new MockHttpServletRequest("GET", path);
        request.setServerName("blog.internal");
        request.setServerPort(8080);
        request.addHeader(HttpHeaders.ORIGIN, origin);
        return originCheck.beforeHandshake(new ServletServerHttpRequest(request),
                new ServletServerHttpResponse(new MockHttpServletResponse()), handler.getWebSocketHandler(), new HashMap<>());
    }
}
