package com.easyjob.excel;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.net.InetSocketAddress;
import java.nio.file.Path;
import java.time.LocalDateTime;
import java.util.List;
import java.util.stream.IntStream;

import static org.mockito.Mockito.*;

class ExcelWorkerCleanupTest {
    @TempDir Path output;

    @Test
    void advancesPastAFailingBatchAndRetriesItAfterWrapping() throws Exception {
        var jobs = mock(ExcelJobMapper.class);
        var expiredAt = LocalDateTime.of(2026, 11, 1, 0, 0);
        var failing = IntStream.rangeClosed(1, 5)
                .mapToObj(i -> new ExcelJobMapper.ExpiredResult("job-" + i, 42, null, expiredAt)).toList();
        var later = new ExcelJobMapper.ExpiredResult("job-6", 42, null, expiredAt);
        when(jobs.expiredResults(null)).thenReturn(failing);
        when(jobs.expiredResults(failing.getLast())).thenReturn(List.of(later));
        when(jobs.expiredResults(later)).thenReturn(List.of());
        var json = new ObjectMapper();
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/internal/excel/datasets/purge", exchange -> {
            var body = json.readTree(exchange.getRequestBody());
            exchange.sendResponseHeaders(later.jobNo().equals(body.path("jobNo").asText()) ? 204 : 503, -1);
            exchange.close();
        });
        server.start();
        var worker = new ExcelWorker(jobs, "http://127.0.0.1:" + server.getAddress().getPort(),
                "test-key-for-excel-notification-12345", output, 10, json,
                new ReportRegistry(List.of(), mock(WorkbookTemplateService.class)));
        try {
            worker.cleanExpired();
            worker.cleanExpired();
            worker.cleanExpired();
            worker.cleanExpired();
            verify(jobs, times(2)).expiredResults(null);
            verify(jobs).markPurged(later.jobNo());
            for (var failed : failing) verify(jobs, never()).markPurged(failed.jobNo());
        } finally {
            worker.close();
            server.stop(0);
        }
    }
}
