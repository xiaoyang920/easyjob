package com.easyjob.excel;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ProblemDetail;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MaxUploadSizeExceededException;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/internal/excel/templates")
class WorkbookTemplateController {
    private static final String KEY = "X-Excel-Key";
    private static final MediaType XLSX = MediaType.parseMediaType(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
    private final WorkbookTemplateService templates;
    private final byte[] key;

    WorkbookTemplateController(WorkbookTemplateService templates, @Value("${easyjob.excel.service-key}") String key) {
        this.templates = templates;
        this.key = key.getBytes(StandardCharsets.UTF_8);
    }

    @GetMapping
    List<WorkbookTemplateService.Catalog> catalog(@RequestHeader(value = KEY, defaultValue = "") String supplied) {
        ExcelJobController.authorize(key, supplied);
        return templates.catalog();
    }

    @GetMapping("/{code}")
    List<WorkbookTemplateService.Version> history(@RequestHeader(value = KEY, defaultValue = "") String supplied,
                                                  @PathVariable String code) {
        ExcelJobController.authorize(key, supplied);
        return templates.history(report(code));
    }

    @GetMapping("/{code}/starter")
    ResponseEntity<byte[]> starter(@RequestHeader(value = KEY, defaultValue = "") String supplied,
                                    @PathVariable String code) throws IOException {
        ExcelJobController.authorize(key, supplied);
        return workbook(templates.starter(report(code)));
    }

    @GetMapping("/{code}/{version}/file")
    ResponseEntity<byte[]> file(@RequestHeader(value = KEY, defaultValue = "") String supplied,
                                 @PathVariable String code, @PathVariable int version) {
        ExcelJobController.authorize(key, supplied);
        try {
            return workbook(templates.load(report(code).code, version).bytes());
        } catch (org.springframework.dao.EmptyResultDataAccessException error) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "找不到模板版本");
        }
    }

    @PostMapping(path = "/{code}/inspect", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    List<WorkbookUpload.Sheet> inspect(@RequestHeader(value = KEY, defaultValue = "") String supplied,
                                     @PathVariable String code, @RequestParam MultipartFile file) throws IOException {
        ExcelJobController.authorize(key, supplied);
        report(code);
        return WorkbookUpload.inspect(bytes(file));
    }

    @PostMapping(path = "/{code}/preview", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    ResponseEntity<byte[]> preview(@RequestHeader(value = KEY, defaultValue = "") String supplied,
                                   @PathVariable String code, @RequestParam MultipartFile file,
                                   @RequestParam String bindings) throws IOException {
        ExcelJobController.authorize(key, supplied);
        return workbook(templates.preview(report(code), bytes(file), templates.bindings(bindings)));
    }

    @PostMapping(path = "/{code}/publish", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    Map<String, Integer> publish(@RequestHeader(value = KEY, defaultValue = "") String supplied,
                                 @PathVariable String code, @RequestParam MultipartFile file,
                                 @RequestParam String bindings, @RequestParam int expectedVersion,
                                 @RequestParam long actor) throws IOException {
        ExcelJobController.authorize(key, supplied);
        return Map.of("version", templates.publish(report(code), expectedVersion, actor,
                WorkbookTemplateService.fileName(file.getOriginalFilename()), bytes(file), templates.bindings(bindings)));
    }

    record Activation(int version, int expectedVersion) {}

    @PostMapping("/{code}/activate")
    Map<String, Integer> activate(@RequestHeader(value = KEY, defaultValue = "") String supplied,
                                  @PathVariable String code, @RequestBody Activation request) {
        ExcelJobController.authorize(key, supplied);
        return Map.of("version", templates.activate(report(code), request.version(), request.expectedVersion()));
    }

    @ExceptionHandler(ResponseStatusException.class)
    ResponseEntity<ProblemDetail> problem(ResponseStatusException error) {
        var problem = ProblemDetail.forStatus(error.getStatusCode());
        problem.setDetail(error.getReason());
        return ResponseEntity.status(error.getStatusCode()).body(problem);
    }

    @ExceptionHandler(MaxUploadSizeExceededException.class)
    ResponseEntity<ProblemDetail> tooLarge() {
        return problem(new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE, "模板不能超过 1 MB"));
    }

    private static byte[] bytes(MultipartFile file) throws IOException {
        WorkbookTemplateService.fileName(file.getOriginalFilename());
        if (file.isEmpty() || file.getSize() > WorkbookUpload.MAX_BYTES) {
            throw WorkbookUpload.invalid("请上传不超过 1 MB 的 Excel 模板");
        }
        return file.getBytes();
    }

    private static TemplateReport report(String code) {
        var report = TemplateReport.find(code);
        if (report == null) throw new ResponseStatusException(HttpStatus.NOT_FOUND, "找不到报表");
        return report;
    }

    private static ResponseEntity<byte[]> workbook(byte[] bytes) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).contentType(XLSX).body(bytes);
    }
}
