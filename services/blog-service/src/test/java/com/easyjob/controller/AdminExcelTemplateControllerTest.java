package com.easyjob.controller;

import com.easyjob.exception.BusinessException;
import com.easyjob.service.AdminConsoleService;
import com.easyjob.service.AdminStatisticsExcelClient;
import com.easyjob.utils.UserContext;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockMultipartFile;

import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class AdminExcelTemplateControllerTest {
    private static final String KEY = "test-key-for-export-template-abcdef";

    @Test
    void rejectsPublicationBeforeContactingExcelWhenPermissionIsMissing() {
        var admin = mock(AdminConsoleService.class);
        var excel = mock(AdminStatisticsExcelClient.class);
        doThrow(new BusinessException(403, "没有权限")).when(admin).requirePermission(10L, "statistics.templates.manage");
        var controller = new AdminExcelTemplateController(admin, excel);
        UserContext.setUserId(10L);
        try {
            assertEquals(403, assertThrows(BusinessException.class,
                    () -> controller.publish("community-daily", file(), "[]", 1)).getCode());
            assertEquals(403, assertThrows(BusinessException.class, () -> controller.activate("community-daily",
                    new AdminExcelTemplateController.Activation(1, 2))).getCode());
            verifyNoInteractions(excel);
        } finally {
            UserContext.clear();
        }
    }

    @Test
    void proxiesMultipartAndUsesTheAuthenticatedAdministratorId() throws Exception {
        var headers = new AtomicReference<String>();
        var body = new AtomicReference<String>();
        var key = new AtomicReference<String>();
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/internal/excel/templates/community-daily/publish", exchange -> {
            headers.set(exchange.getRequestHeaders().getFirst("Content-Type"));
            key.set(exchange.getRequestHeaders().getFirst("X-Excel-Key"));
            body.set(new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
            byte[] json = "{\"version\":2}".getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            exchange.sendResponseHeaders(200, json.length);
            exchange.getResponseBody().write(json);
            exchange.close();
        });
        server.start();
        var admin = mock(AdminConsoleService.class);
        var client = new AdminStatisticsExcelClient("http://127.0.0.1:" + server.getAddress().getPort(), KEY);
        var controller = new AdminExcelTemplateController(admin, client);
        UserContext.setUserId(42L);
        try {
            var result = controller.publish("community-daily", file(), "[]", 1);
            assertEquals(2, result.getData().path("version").asInt());
            assertEquals(KEY, key.get());
            assertTrue(headers.get().startsWith("multipart/form-data;"));
            assertTrue(body.get().contains("filename=\"report.xlsx\""));
            assertTrue(body.get().matches("(?s).*name=\"actor\".*\\r\\n\\r\\n42\\r\\n.*"));
            verify(admin).requirePermission(42L, "statistics.templates.manage");
        } finally {
            UserContext.clear();
            server.stop(0);
        }
    }

    private static MockMultipartFile file() {
        return new MockMultipartFile("file", "report.xlsx", "application/octet-stream", new byte[]{1, 2, 3});
    }
}
