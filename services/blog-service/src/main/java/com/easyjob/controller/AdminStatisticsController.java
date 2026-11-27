package com.easyjob.controller;

import com.easyjob.service.AdminStatisticsService;
import com.easyjob.service.AdminStatisticsExcelClient;
import com.easyjob.utils.UserContext;
import com.easyjob.vo.ResponseVO;
import lombok.RequiredArgsConstructor;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
import java.nio.charset.StandardCharsets;
import java.time.YearMonth;
import java.time.format.DateTimeParseException;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import com.easyjob.service.AdminStatisticsService.Report;
import org.springframework.web.server.ResponseStatusException;

@RestController @RequestMapping("/api/admin/statistics") @RequiredArgsConstructor
public class AdminStatisticsController {
    private final AdminStatisticsService statistics;
    private final AdminStatisticsExcelClient excel;

    public record ExportRequest(UUID requestId, Integer days, String source, String reportCode, String month) {}
    @GetMapping public ResponseVO<?> report(@RequestParam(defaultValue="30") int days,@RequestParam(defaultValue="business") String source) {
        return ResponseVO.success(statistics.statistics(UserContext.getUserId(),days,source));
    }
    @GetMapping("/export") public ResponseEntity<byte[]> export(@RequestParam(defaultValue="30") int days,@RequestParam(defaultValue="business") String source) {
        Report report=statistics.statistics(UserContext.getUserId(),days,source);
        byte[] bytes=statistics.workbook(report);
        String filename="EasyJob统计_"+AdminStatisticsService.sourceLabel(source)+"_"+report.from()+"_"+report.to()+".xlsx";
        return attachment(bytes, filename);
    }

    @PostMapping("/export-jobs")
    public ResponseVO<AdminStatisticsExcelClient.JobView> submitExport(@RequestBody ExportRequest request) {
        Long actor = UserContext.getUserId();
        statistics.requireExportPermission(actor);
        if (request.requestId() == null) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "缺少导出请求编号");
        }
        String source = request.source() == null ? "business" : request.source().strip().toLowerCase(Locale.ROOT);
        String reportCode = request.reportCode() == null ? "community-daily" : request.reportCode();
        AdminStatisticsService.DateRange range;
        String requestParams;
        switch (reportCode) {
            case "community-daily" -> {
                int days = request.days() == null ? 30 : request.days();
                range = statistics.exportRange(actor, days, source);
                requestParams = "{\"days\":" + days + ",\"source\":\"" + source + "\"}";
            }
            case "community-monthly" -> {
                YearMonth month;
                try {
                    month = YearMonth.parse(request.month() == null ? "" : request.month());
                } catch (DateTimeParseException error) {
                    throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请选择正确的统计月份");
                }
                range = statistics.monthlyExportRange(month, source);
                requestParams = "{\"month\":\"" + month + "\",\"source\":\"" + source + "\"}";
            }
            default -> throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "不支持该导出报表");
        }
        return ResponseVO.success(excel.submit(new AdminStatisticsExcelClient.Submission(
                actor, request.requestId(), reportCode, requestParams,
                Map.of("from", range.from().toString(), "to", range.to().toString(), "source", source))));
    }

    @GetMapping("/export-jobs/{jobNo}")
    public ResponseVO<AdminStatisticsExcelClient.JobView> exportStatus(@PathVariable UUID jobNo) {
        Long actor = UserContext.getUserId();
        statistics.requireExportPermission(actor);
        return ResponseVO.success(excel.status(actor, jobNo));
    }

    @GetMapping("/export-jobs/{jobNo}/file")
    public ResponseEntity<byte[]> downloadExport(@PathVariable UUID jobNo) {
        Long actor = UserContext.getUserId();
        statistics.requireExportPermission(actor);
        var exported = excel.download(actor, jobNo);
        byte[] bytes = exported.getBody();
        if (bytes == null) throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "导出文件暂时无法下载");
        String title = "community-monthly".equals(exported.getHeaders().getFirst("X-Excel-Report-Code"))
                ? "社区运营月报" : "社区每日统计";
        return attachment(bytes, "EasyJob" + title + "_" + jobNo + ".xlsx");
    }

    private static ResponseEntity<byte[]> attachment(byte[] bytes, String filename) {
        return ResponseEntity.ok().contentType(MediaType.parseMediaType("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
                .header(HttpHeaders.CONTENT_DISPOSITION,ContentDisposition.attachment().filename(filename,StandardCharsets.UTF_8).build().toString())
                .cacheControl(CacheControl.noStore()).contentLength(bytes.length).body(bytes);
    }
}
