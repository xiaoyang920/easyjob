package com.easyjob.controller;

import com.easyjob.service.AdminConsoleService;
import com.easyjob.service.AdminStatisticsExcelClient;
import com.easyjob.utils.UserContext;
import com.easyjob.vo.ResponseVO;
import com.fasterxml.jackson.databind.JsonNode;
import org.springframework.http.CacheControl;
import org.springframework.http.ContentDisposition;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;

import java.nio.charset.StandardCharsets;

@RestController
@RequestMapping("/api/admin/statistics/templates")
public class AdminExcelTemplateController {
    private static final String MANAGE_TEMPLATES = "statistics.templates.manage";
    private static final MediaType XLSX = MediaType.parseMediaType(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");

    private final AdminConsoleService admin;
    private final AdminStatisticsExcelClient excel;

    public AdminExcelTemplateController(AdminConsoleService admin, AdminStatisticsExcelClient excel) {
        this.admin = admin;
        this.excel = excel;
    }

    @GetMapping
    public ResponseVO<JsonNode> catalog() {
        authorize();
        return ResponseVO.success(excel.templateCatalog());
    }

    @GetMapping("/{code}")
    public ResponseVO<JsonNode> history(@PathVariable String code) {
        authorize();
        return ResponseVO.success(excel.templateHistory(code));
    }

    @GetMapping("/{code}/starter")
    public ResponseEntity<byte[]> starter(@PathVariable String code) {
        authorize();
        return workbook(excel.templateStarter(code), "报表模板示例.xlsx");
    }

    @GetMapping("/{code}/{version}/file")
    public ResponseEntity<byte[]> file(@PathVariable String code, @PathVariable int version) {
        authorize();
        return workbook(excel.templateFile(code, version), "报表模板-v" + version + ".xlsx");
    }

    @PostMapping(path = "/{code}/inspect", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    public ResponseVO<JsonNode> inspect(@PathVariable String code, @RequestParam MultipartFile file) {
        authorize();
        return ResponseVO.success(excel.inspectTemplate(code, file));
    }

    @PostMapping(path = "/{code}/preview", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    public ResponseEntity<byte[]> preview(@PathVariable String code, @RequestParam MultipartFile file,
                                           @RequestParam String bindings) {
        authorize();
        return workbook(excel.previewTemplate(code, file, bindings), "报表模板预览.xlsx");
    }

    @PostMapping(path = "/{code}/publish", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    public ResponseVO<JsonNode> publish(@PathVariable String code, @RequestParam MultipartFile file,
                                        @RequestParam String bindings, @RequestParam int expectedVersion) {
        long actor = authorize();
        return ResponseVO.success(excel.publishTemplate(code, file, bindings, expectedVersion, actor));
    }

    public record Activation(int version, int expectedVersion) {}

    @PostMapping("/{code}/activate")
    public ResponseVO<JsonNode> activate(@PathVariable String code, @RequestBody Activation request) {
        authorize();
        return ResponseVO.success(excel.activateTemplate(code, request.version(), request.expectedVersion()));
    }

    private long authorize() {
        Long actor = UserContext.getUserId();
        admin.requirePermission(actor, MANAGE_TEMPLATES);
        return actor;
    }

    private static ResponseEntity<byte[]> workbook(byte[] bytes, String name) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).contentType(XLSX)
                .header(HttpHeaders.CONTENT_DISPOSITION,
                        ContentDisposition.attachment().filename(name, StandardCharsets.UTF_8).build().toString())
                .contentLength(bytes.length).body(bytes);
    }
}
