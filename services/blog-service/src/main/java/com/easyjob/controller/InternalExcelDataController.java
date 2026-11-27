package com.easyjob.controller;

import com.easyjob.config.ChatWebSocketHandler;
import com.easyjob.exception.BusinessException;
import com.easyjob.service.AdminStatisticsService;
import com.easyjob.service.MonthlyStatisticsExport;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.http.HttpStatus;
import org.springframework.http.HttpStatusCode;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.server.ResponseStatusException;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.LocalDate;
import java.time.format.DateTimeParseException;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.Map;
import java.util.UUID;

@RestController
public class InternalExcelDataController {
    private final AdminStatisticsService statistics;
    private final MonthlyStatisticsExport monthly;
    private final byte[] key;

    public InternalExcelDataController(AdminStatisticsService statistics, MonthlyStatisticsExport monthly,
                                       @Value("${EASYJOB_EXCEL_SERVICE_KEY:}") String key) {
        this.statistics = statistics;
        this.monthly = monthly;
        this.key = key.getBytes(StandardCharsets.UTF_8);
    }

    public record DatasetParameters(String from, String to, String source) {}
    public record DatasetQuery(UUID jobNo, long ownerId, String reportCode, int reportVersion, Integer datasetVersion,
                               DatasetParameters parameters, String datasetCode, int offset, int limit) {}
    public record DatasetPage(List<?> rows, Integer nextOffset) {}

    @PostMapping("/internal/excel/datasets/query")
    public DatasetPage query(@RequestHeader(value = "X-Excel-Key", defaultValue = "") String supplied,
                             @RequestBody DatasetQuery query) {
        authorize(supplied);
        DatasetParameters parameters = query.parameters();
        if (query.jobNo() == null || query.ownerId() <= 0 || query.reportCode() == null || query.datasetCode() == null
                || query.reportVersion() < 1 || (query.datasetVersion() == null ? query.reportVersion() : query.datasetVersion()) != 1
                || query.limit() < 1 || query.limit() > 50 || query.offset() < 0
                || parameters == null || parameters.from() == null || parameters.to() == null) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "无效的导出数据请求");
        }
        try {
            LocalDate from = LocalDate.parse(parameters.from());
            LocalDate to = LocalDate.parse(parameters.to());
            String source = parameters.source();
            int offset = query.offset();
            int limit = query.limit();
            if ("community-daily".equals(query.reportCode()) && "community-daily".equals(query.datasetCode())) {
                var rows = statistics.exportPage(query.ownerId(), from, to, source, offset, limit);
                return new DatasetPage(rows, nextOffset(offset, rows.size(), ChronoUnit.DAYS.between(from, to) + 1));
            }
            if ("community-monthly".equals(query.reportCode())) {
                var rows = monthly.dataset(query.jobNo(), query.ownerId(), query.reportVersion(), from, to, source, query.datasetCode());
                if (offset >= rows.size()) return new DatasetPage(List.of(), null);
                int end = Math.min(rows.size(), offset + limit);
                return new DatasetPage(rows.subList(offset, end), nextOffset(offset, end - offset, rows.size()));
            }
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "报表未注册该数据集");
        } catch (BusinessException error) {
            throw new ResponseStatusException(HttpStatusCode.valueOf(error.getCode()), error.getMessage());
        } catch (DateTimeParseException error) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "无效的报表日期", error);
        }
    }

    private static Integer nextOffset(int offset, int pageSize, long total) {
        return (long) offset + pageSize < total ? offset + pageSize : null;
    }

    public record Purge(UUID jobNo, long ownerId) {}

    @PostMapping("/internal/excel/datasets/purge")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void purge(@RequestHeader(value = "X-Excel-Key", defaultValue = "") String supplied,
                      @RequestBody Purge job) {
        authorize(supplied);
        if (job.jobNo() == null || job.ownerId() <= 0) throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        monthly.purge(job.jobNo(), job.ownerId());
    }

    @GetMapping("/internal/excel/community-daily")
    public List<AdminStatisticsService.Daily> daily(
            @RequestHeader(value = "X-Excel-Key", defaultValue = "") String supplied,
            @RequestParam long ownerId,
            @RequestParam @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate from,
            @RequestParam @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate to,
            @RequestParam String source, @RequestParam int offset, @RequestParam int limit) {
        authorize(supplied);
        try {
            return statistics.exportPage(ownerId, from, to, source, offset, limit);
        } catch (BusinessException error) {
            throw new ResponseStatusException(HttpStatusCode.valueOf(error.getCode()), error.getMessage());
        }
    }

    @PostMapping("/internal/excel/job-finished")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void finished(@RequestHeader(value = "X-Excel-Key", defaultValue = "") String supplied,
                         @RequestBody JobFinished job) {
        authorize(supplied);
        if (job.ownerId() <= 0 || job.jobNo() == null
                || !("succeeded".equals(job.status()) || "failed".equals(job.status()))) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        }
        ChatWebSocketHandler.sendToUser(job.ownerId(), Map.of(
                "type", "excel_export_finished", "jobNo", job.jobNo().toString(), "status", job.status()));
    }

    public record JobFinished(UUID jobNo, long ownerId, String status) {}

    @GetMapping("/internal/excel/ready")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void ready(@RequestHeader(value = "X-Excel-Key", defaultValue = "") String supplied) {
        authorize(supplied);
    }

    private void authorize(String supplied) {
        if (key.length < 32 || !MessageDigest.isEqual(key, supplied.getBytes(StandardCharsets.UTF_8))) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        }
    }
}
