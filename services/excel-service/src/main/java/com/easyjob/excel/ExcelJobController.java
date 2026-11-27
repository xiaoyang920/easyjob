package com.easyjob.excel;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.FileSystemResource;
import org.springframework.core.io.Resource;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.time.LocalDate;
import java.security.NoSuchAlgorithmException;
import java.util.UUID;

@RestController
@RequestMapping("/internal/excel/jobs")
public class ExcelJobController {
    private static final MediaType XLSX = MediaType.parseMediaType(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
    private final ExcelJobMapper jobs;
    private final byte[] key;
    private final Path output;
    private final ObjectMapper json;
    private final ReportRegistry reports;

    public ExcelJobController(ExcelJobMapper jobs, @Value("${easyjob.excel.service-key}") String key,
                              @Value("${easyjob.excel.output-dir}") Path output, ObjectMapper json,
                              ReportRegistry reports) {
        this.jobs = jobs;
        this.key = key.getBytes(StandardCharsets.UTF_8);
        if (this.key.length < 32) throw new IllegalArgumentException("Excel service key must be at least 32 bytes");
        this.output = output;
        this.json = json;
        this.reports = reports;
    }

    record Submission(long ownerId, UUID requestId, String reportCode, String requestParams, JsonNode parameters) {}

    @PostMapping
    public ExcelJob.View submit(@RequestHeader("X-Excel-Key") String supplied, @RequestBody Submission request) {
        authorize(supplied);
        if (request.ownerId() <= 0 || request.requestId() == null || request.reportCode() == null
                || request.requestParams() == null || request.requestParams().length() > 8192
                || request.parameters() == null || !request.parameters().isObject()) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Invalid export parameters");
        }
        byte[] hash = digest(request.requestParams());
        try {
            JsonNode requestParameters = json.readTree(request.requestParams());
            if (requestParameters == null || !requestParameters.isObject()) {
                throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Invalid request parameters");
            }
        } catch (JsonProcessingException error) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Invalid request parameters", error);
        }
        ExcelJob job = jobs.byRequest(request.ownerId(), request.requestId().toString());
        if (job == null) {
            ReportRenderer report = reports.latest(request.reportCode()).orElseThrow(() ->
                    new ResponseStatusException(HttpStatus.BAD_REQUEST, "Unknown Excel report"));
            jobs.enqueue(UUID.randomUUID().toString(), request.ownerId(), request.requestId().toString(), report.code(),
                    report.version(), request.requestParams(), hash, request.parameters().toString(), report.retentionDays());
            job = jobs.byRequest(request.ownerId(), request.requestId().toString());
        }
        if (job == null) throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE);
        if (!job.reportCode().equals(request.reportCode()) || !MessageDigest.isEqual(job.paramsHash(), hash)) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "Request already used with different parameters");
        }
        return view(job);
    }

    @GetMapping("/{jobNo}")
    public ExcelJob.View status(@RequestHeader("X-Excel-Key") String supplied,
                                @PathVariable UUID jobNo, @RequestParam long ownerId) {
        return view(ownedJob(supplied, jobNo, ownerId));
    }

    @GetMapping("/{jobNo}/file")
    public ResponseEntity<Resource> file(@RequestHeader("X-Excel-Key") String supplied,
                                         @PathVariable UUID jobNo, @RequestParam long ownerId) {
        ExcelJob job = ownedJob(supplied, jobNo, ownerId);
        if (job.expired()) throw new ResponseStatusException(HttpStatus.GONE);
        if (!"succeeded".equals(job.status())) throw new ResponseStatusException(HttpStatus.CONFLICT);
        String name = job.fileName();
        if (!validFileName(job.jobNo(), name)) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE);
        }
        Path path = output.resolve(name);
        if (!Files.isRegularFile(path)) throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE);
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).contentType(XLSX)
                .header("X-Excel-Report-Code", job.reportCode())
                .body(new FileSystemResource(path));
    }

    static boolean validFileName(String jobNo, String fileName) {
        return fileName != null && fileName.matches(jobNo + "-[a-f0-9-]{36}\\.xlsx");
    }

    private ExcelJob.View view(ExcelJob job) {
        try {
            JsonNode parameters = json.readTree(job.paramsJson());
            return new ExcelJob.View(job.jobNo(), job.status(), job.attempts(), job.rowCount(), job.lastError(),
                    date(parameters, "from"), date(parameters, "to"), parameters.path("source").asText(null),
                    job.reportCode(), job.reportVersion(), job.expired());
        } catch (JsonProcessingException error) {
            throw new IllegalStateException("Invalid stored Excel report parameters", error);
        }
    }

    private static LocalDate date(JsonNode parameters, String field) {
        String value = parameters.path(field).asText(null);
        return value == null ? null : LocalDate.parse(value);
    }

    private static byte[] digest(String parameters) {
        try {
            return MessageDigest.getInstance("SHA-256").digest(parameters.getBytes(StandardCharsets.UTF_8));
        } catch (NoSuchAlgorithmException error) {
            throw new IllegalStateException(error);
        }
    }

    private ExcelJob ownedJob(String supplied, UUID jobNo, long ownerId) {
        authorize(supplied);
        ExcelJob job = jobs.byOwner(jobNo.toString(), ownerId);
        if (job == null) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        return job;
    }

    private void authorize(String supplied) {
        authorize(key, supplied);
    }

    static void authorize(byte[] key, String supplied) {
        if (key.length < 32 || !MessageDigest.isEqual(key, supplied.getBytes(StandardCharsets.UTF_8))) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        }
    }
}
