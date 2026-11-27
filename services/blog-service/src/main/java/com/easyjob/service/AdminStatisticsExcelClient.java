package com.easyjob.service;

import com.fasterxml.jackson.databind.JsonNode;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ProblemDetail;
import org.springframework.http.ResponseEntity;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Service;
import org.springframework.util.LinkedMultiValueMap;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.client.RestClientResponseException;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.server.ResponseStatusException;

import java.net.http.HttpClient;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.LocalDate;
import java.util.Map;
import java.util.UUID;
import java.util.function.Supplier;

@Service
public class AdminStatisticsExcelClient {
    private final RestClient client;
    private final boolean configured;

    public AdminStatisticsExcelClient(@Value("${EASYJOB_EXCEL_URL:http://127.0.0.1:8083}") String url,
                                      @Value("${EASYJOB_EXCEL_SERVICE_KEY:}") String key) {
        HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3)).build();
        JdkClientHttpRequestFactory factory = new JdkClientHttpRequestFactory(http);
        factory.setReadTimeout(Duration.ofSeconds(10));
        this.configured = key.getBytes(StandardCharsets.UTF_8).length >= 32;
        this.client = RestClient.builder().baseUrl(url).requestFactory(factory)
                .defaultHeader("X-Excel-Key", key).build();
    }

    public record Submission(Long ownerId, UUID requestId, String reportCode, String requestParams,
                             Map<String, String> parameters) {}
    public record JobView(String jobNo, String status, int attempts, Long rowCount, String error,
                          LocalDate from, LocalDate to, String source, String reportCode, int reportVersion,
                          boolean expired) {}

    public JobView submit(Submission request) {
        return call(() -> client.post().uri("/internal/excel/jobs").body(request).retrieve().body(JobView.class),
                "同一个请求编号已用于其他统计条件");
    }

    public JobView status(Long owner, UUID jobNo) {
        return call(() -> client.get().uri("/internal/excel/jobs/{jobNo}?ownerId={owner}", jobNo, owner)
                .retrieve().body(JobView.class), "");
    }

    public ResponseEntity<byte[]> download(Long owner, UUID jobNo) {
        return call(() -> client.get().uri("/internal/excel/jobs/{jobNo}/file?ownerId={owner}", jobNo, owner)
                .retrieve().toEntity(byte[].class), "导出文件尚未生成");
    }

    private static final String TEMPLATES = "/internal/excel/templates";

    public JsonNode templateCatalog() {
        return templateCall(() -> client.get().uri(TEMPLATES).retrieve().body(JsonNode.class));
    }

    public JsonNode templateHistory(String code) {
        return templateCall(() -> client.get().uri(TEMPLATES + "/{code}", code).retrieve().body(JsonNode.class));
    }

    public byte[] templateStarter(String code) {
        return templateCall(() -> client.get().uri(TEMPLATES + "/{code}/starter", code).retrieve().body(byte[].class));
    }

    public byte[] templateFile(String code, int version) {
        return templateCall(() -> client.get().uri(TEMPLATES + "/{code}/{version}/file", code, version)
                .retrieve().body(byte[].class));
    }

    public JsonNode inspectTemplate(String code, MultipartFile file) {
        return uploadTemplate(code, "inspect", file, Map.of(), JsonNode.class);
    }

    public byte[] previewTemplate(String code, MultipartFile file, String bindings) {
        return uploadTemplate(code, "preview", file, Map.of("bindings", bindings), byte[].class);
    }

    public JsonNode publishTemplate(String code, MultipartFile file, String bindings, int version, long actor) {
        return uploadTemplate(code, "publish", file,
                Map.of("bindings", bindings, "expectedVersion", version, "actor", actor), JsonNode.class);
    }

    public JsonNode activateTemplate(String code, int version, int expectedVersion) {
        return templateCall(() -> client.post().uri(TEMPLATES + "/{code}/activate", code)
                .body(Map.of("version", version, "expectedVersion", expectedVersion)).retrieve().body(JsonNode.class));
    }

    private <T> T uploadTemplate(String code, String action, MultipartFile file, Map<String, Object> fields, Class<T> type) {
        if (file.isEmpty() || file.getSize() > 1024 * 1024) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请选择不超过 1 MB 的 .xlsx 文件");
        }
        var parts = new LinkedMultiValueMap<String, Object>();
        parts.add("file", file.getResource());
        fields.forEach((name, value) -> parts.add(name, value.toString()));
        return templateCall(() -> client.post().uri(TEMPLATES + "/{code}/{action}", code, action)
                .contentType(MediaType.MULTIPART_FORM_DATA).body(parts).retrieve().body(type));
    }

    private <T> T templateCall(Supplier<T> request) {
        if (!configured) throw unavailable(null);
        try {
            T result = request.get();
            if (result == null) throw unavailable(null);
            return result;
        } catch (RestClientResponseException error) {
            int status = error.getStatusCode().value();
            if (status == 400 || status == 404 || status == 409 || status == 413) {
                String detail = "无法处理模板，请检查文件和工作表绑定";
                try {
                    ProblemDetail problem = error.getResponseBodyAs(ProblemDetail.class);
                    if (problem != null && problem.getDetail() != null) detail = problem.getDetail();
                } catch (RestClientException | IllegalStateException ignored) {
                    // Use the local message if the response has no problem detail.
                }
                throw new ResponseStatusException(error.getStatusCode(), detail);
            }
            throw unavailable(error);
        } catch (RestClientException error) {
            throw unavailable(error);
        }
    }

    private <T> T call(Supplier<T> request, String conflictMessage) {
        if (!configured) throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "Excel 导出服务尚未配置");
        try {
            T result = request.get();
            if (result == null) throw unavailable(null);
            return result;
        } catch (RestClientResponseException error) {
            if (error.getStatusCode() == HttpStatus.NOT_FOUND) {
                throw new ResponseStatusException(HttpStatus.NOT_FOUND, "导出任务不存在");
            }
            if (error.getStatusCode() == HttpStatus.CONFLICT) {
                throw new ResponseStatusException(HttpStatus.CONFLICT, conflictMessage);
            }
            if (error.getStatusCode() == HttpStatus.GONE) {
                throw new ResponseStatusException(HttpStatus.GONE, "导出文件已过期，请重新导出");
            }
            throw unavailable(error);
        } catch (RestClientException error) {
            throw unavailable(error);
        }
    }

    private static ResponseStatusException unavailable(Throwable cause) {
        return new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "Excel 导出服务暂时不可用", cause);
    }
}
