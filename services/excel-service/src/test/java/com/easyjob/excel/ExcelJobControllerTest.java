package com.easyjob.excel;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.core.io.Resource;
import org.springframework.http.HttpStatus;
import org.springframework.web.server.ResponseStatusException;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.time.LocalDate;
import java.util.List;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class ExcelJobControllerTest {
    private static final String KEY = "test-key-for-excel-controller-12345";
    private static final String FILTERS = "{\"days\":30,\"source\":\"business\"}";
    private final ObjectMapper json = new ObjectMapper();
    @TempDir Path directory;

    @Test
    void retainsJobVersionAndDatesWhenRetriedAcrossMidnight() throws Exception {
        UUID requestId = UUID.randomUUID();
        ExcelJob stored = stored("succeeded", false);
        ExcelJobMapper jobs = mock(ExcelJobMapper.class);
        when(jobs.byRequest(42, requestId.toString())).thenReturn(stored);
        var controller = new ExcelJobController(jobs, KEY, directory, json, new ReportRegistry(List.of(), mock(WorkbookTemplateService.class)));
        var afterMidnight = json.readTree("{\"from\":\"2026-10-03\",\"to\":\"2026-11-01\",\"source\":\"business\"}");

        var retried = controller.submit(KEY, new ExcelJobController.Submission(
                42, requestId, "community-daily", FILTERS, afterMidnight));
        assertEquals(stored.jobNo(), retried.jobNo());
        assertEquals(1, retried.reportVersion());
        assertEquals(LocalDate.of(2026, 10, 31), retried.to());
        assertEquals(LocalDate.of(2026, 10, 2), retried.from());

        for (var conflict : List.of(new ExcelJobController.Submission(
                42, requestId, "community-monthly", FILTERS, afterMidnight), new ExcelJobController.Submission(
                42, requestId, "community-daily", FILTERS.replace("business", "all"), afterMidnight))) {
            assertEquals(HttpStatus.CONFLICT, assertThrows(ResponseStatusException.class,
                    () -> controller.submit(KEY, conflict)).getStatusCode());
        }
        verify(jobs, times(3)).byRequest(42, requestId.toString());
        verifyNoMoreInteractions(jobs);
    }

    @Test
    void preservesLegacyFileAndChecksOwnershipBeforeServingIt() throws Exception {
        ExcelJob stored = stored("succeeded", false);
        var jobNo = UUID.fromString(stored.jobNo());
        ExcelJobMapper jobs = mock(ExcelJobMapper.class);
        when(jobs.byOwner(jobNo.toString(), 42)).thenReturn(stored);
        byte[] contents = {1, 2, 3};
        Files.write(directory.resolve(stored.fileName()), contents);
        var controller = new ExcelJobController(jobs, KEY, directory, json, new ReportRegistry(List.of(), mock(WorkbookTemplateService.class)));

        assertEquals(65536L, controller.status(KEY, jobNo, 42).rowCount());
        Resource file = controller.file(KEY, jobNo, 42).getBody();
        assertNotNull(file);
        assertArrayEquals(contents, file.getContentAsByteArray());
        assertEquals(HttpStatus.NOT_FOUND, assertThrows(ResponseStatusException.class,
                () -> controller.file(KEY, jobNo, 43)).getStatusCode());
    }

    private static ExcelJob stored(String status, boolean expired) throws Exception {
        String jobNo = UUID.randomUUID().toString();
        byte[] hash = MessageDigest.getInstance("SHA-256").digest(FILTERS.getBytes(StandardCharsets.UTF_8));
        return new ExcelJob(jobNo, 42, "community-daily", 1, hash,
                "{\"from\":\"2026-10-02\",\"to\":\"2026-10-31\",\"source\":\"business\"}",
                status, 1, 65536L, jobNo + "-" + UUID.randomUUID() + ".xlsx", null, expired);
    }
}
