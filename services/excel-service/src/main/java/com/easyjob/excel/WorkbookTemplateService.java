package com.easyjob.excel;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;
import org.springframework.core.io.ByteArrayResource;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

@Service
class WorkbookTemplateService {
    record Binding(String sheet, String dataset) {}
    record ResolvedSheet(WorkbookUpload.Sheet sheet, String dataset) {}
    record Catalog(String code, String label, int activeVersion, List<TemplateReport.Dataset> datasets) {}
    record Version(int version, String fileName, LocalDateTime publishedAt, String publishedBy, boolean builtIn) {}
    record Stored(byte[] bytes, List<ResolvedSheet> bindings) {}

    private final JdbcTemplate jdbc;
    private final ObjectMapper json;

    WorkbookTemplateService(JdbcTemplate jdbc, ObjectMapper json) {
        this.jdbc = jdbc;
        this.json = json;
    }

    List<Catalog> catalog() {
        Map<String, Integer> active = new HashMap<>();
        jdbc.query("SELECT report_code, active_version FROM excel_template_head", (org.springframework.jdbc.core.RowCallbackHandler)
                row -> active.put(row.getString(1), row.getInt(2)));
        return Arrays.stream(TemplateReport.values()).map(report -> new Catalog(report.code, report.label,
                active.getOrDefault(report.code, 1), report.datasets)).toList();
    }

    int activeVersion(String reportCode) {
        var versions = jdbc.queryForList("SELECT active_version FROM excel_template_head WHERE report_code = ?",
                Integer.class, reportCode);
        return versions.isEmpty() ? 1 : versions.getFirst();
    }

    List<Version> history(TemplateReport report) {
        var versions = new ArrayList<>(jdbc.query("""
                SELECT report_version, file_name, published_at, published_by FROM excel_template_version
                WHERE report_code = ? ORDER BY report_version DESC
                """, (row, index) -> new Version(row.getInt(1), row.getString(2),
                row.getObject(3, LocalDateTime.class), Long.toString(row.getLong(4)), false), report.code));
        versions.add(new Version(1, "内置模板", null, null, true));
        return versions;
    }

    Stored load(String code, int version) {
        return jdbc.queryForObject("""
                SELECT template_xlsx, bindings_json FROM excel_template_version
                WHERE report_code = ? AND report_version = ?
                """, (row, index) -> new Stored(row.getBytes(1), read(row.getString(2))), code, version);
    }

    List<Binding> bindings(String input) {
        try {
            if (input == null || input.length() > 8192) throw WorkbookUpload.invalid("缺少工作表绑定");
            return json.readValue(input, new TypeReference<List<Binding>>() {});
        } catch (JsonProcessingException error) {
            throw WorkbookUpload.invalid("工作表绑定格式不正确");
        }
    }

    List<ResolvedSheet> resolve(TemplateReport report, byte[] bytes, List<Binding> requested) {
        if (requested == null || requested.isEmpty() || requested.size() > 12) {
            throw WorkbookUpload.invalid("请至少绑定一个数据集");
        }
        Map<String, String> bySheet = new HashMap<>();
        for (Binding item : requested) {
            if (item == null || item.sheet() == null || item.dataset() == null || report.dataset(item.dataset()) == null
                    || bySheet.putIfAbsent(item.sheet(), item.dataset()) != null) {
                throw WorkbookUpload.invalid("工作表重复或数据集不属于当前报表");
            }
        }
        var resolved = new ArrayList<ResolvedSheet>();
        for (var sheet : WorkbookUpload.inspect(bytes)) {
            String code = bySheet.remove(sheet.name());
            if (sheet.alias() == null && code != null) throw WorkbookUpload.invalid("工作表缺少明细占位符：" + sheet.name());
            if (sheet.alias() != null && code == null) throw WorkbookUpload.invalid("请为工作表选择数据集：" + sheet.name());
            if (code != null && !report.dataset(code).fieldCodes().containsAll(sheet.fields())) {
                throw WorkbookUpload.invalid("数据集与工作表的字段不匹配：" + sheet.name());
            }
            if (code != null || !sheet.fixedFields().isEmpty()) resolved.add(new ResolvedSheet(sheet, code));
        }
        if (!bySheet.isEmpty()) throw WorkbookUpload.invalid("模板中找不到所配置的工作表");
        return resolved;
    }

    @Transactional
    public int publish(TemplateReport report, int expectedVersion, long actor, String fileName, byte[] bytes,
                       List<Binding> bindings) {
        if (actor <= 0 || expectedVersion <= 0) throw WorkbookUpload.invalid("发布参数无效");
        var resolved = resolve(report, bytes, bindings);
        requireActiveVersion(report, expectedVersion);
        Integer highest = jdbc.queryForObject("""
                SELECT COALESCE(MAX(report_version), 1) FROM excel_template_version WHERE report_code = ?
                """, Integer.class, report.code);
        int next = Math.addExact(highest, 1);
        jdbc.update("""
                INSERT INTO excel_template_version
                    (report_code, report_version, file_name, template_xlsx, bindings_json, published_by, published_at)
                VALUES (?, ?, ?, ?, ?, ?, UTC_TIMESTAMP(6))
                """, report.code, next, fileName, bytes, encode(resolved), actor);
        setActiveVersion(report, next);
        return next;
    }

    @Transactional
    public int activate(TemplateReport report, int version, int expectedVersion) {
        if (version < 1 || expectedVersion < 1) throw WorkbookUpload.invalid("模板版本无效");
        requireActiveVersion(report, expectedVersion);
        if (version != 1 && jdbc.queryForList("""
                SELECT report_version FROM excel_template_version WHERE report_code = ? AND report_version = ?
                """, Integer.class, report.code, version).isEmpty()) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "找不到模板版本");
        }
        if (version != expectedVersion) setActiveVersion(report, version);
        return version;
    }

    private void requireActiveVersion(TemplateReport report, int expectedVersion) {
        Integer active = jdbc.queryForObject("SELECT active_version FROM excel_template_head WHERE report_code = ? FOR UPDATE",
                Integer.class, report.code);
        if (active == null || active != expectedVersion) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "在用模板版本已变更，请刷新后重试");
        }
    }

    private void setActiveVersion(TemplateReport report, int version) {
        jdbc.update("UPDATE excel_template_head SET active_version = ? WHERE report_code = ?", version, report.code);
    }

    byte[] preview(TemplateReport report, byte[] bytes, List<Binding> bindings) throws IOException {
        var resolved = resolve(report, bytes, bindings);
        var output = new ByteArrayOutputStream();
        TemplateWorkbook.write(output, new ByteArrayResource(bytes), UploadedWorkbook.bind(resolved,
                Map.of("from", "2026-01-01", "to", "2026-01-31", "source", "样例数据"),
                (code, offset) -> new ReportContext.Page(code.equals("summary")
                        ? List.of(sample(code, 1)) : List.of(sample(code, 1), sample(code, 2)), null)));
        return output.toByteArray();
    }

    private static Map<String, Object> sample(String dataset, int row) {
        return switch (dataset) {
            case "summary" -> Map.of("capturedAt", "2026-02-01T00:00:00Z", "readingUsers", 16);
            case "topArticles" -> Map.of("title", "示例文章 " + row, "views", 123 - row);
            default -> Map.of("date", "2026-01-0" + row, "newUsers", row, "newArticles", 2,
                    "readingSeconds", 345.5, "readingUsers", 4);
        };
    }

    byte[] starter(TemplateReport report) throws IOException {
        try (var workbook = new XSSFWorkbook(); var output = new ByteArrayOutputStream()) {
            for (var dataset : report.datasets) {
                var sheet = workbook.createSheet(dataset.label());
                sheet.createRow(0).createCell(0).setCellValue("{from} 至 {to} · {source}");
                var header = sheet.createRow(1);
                var placeholders = sheet.createRow(2);
                int column = 0;
                for (var field : dataset.columns()) {
                    header.createCell(column).setCellValue(field.label());
                    placeholders.createCell(column).setCellValue("{data." + field.code() + "}");
                    sheet.setColumnWidth(column++, 20 * 256);
                }
            }
            workbook.write(output);
            return output.toByteArray();
        }
    }

    static String fileName(String name) {
        if (name == null || name.isBlank() || name.length() > 160 || !name.toLowerCase(Locale.ROOT).endsWith(".xlsx")
                || name.chars().anyMatch(ch -> ch == '/' || ch == '\\' || Character.isISOControl(ch))) {
            throw WorkbookUpload.invalid("请选择 .xlsx 模板文件");
        }
        return name;
    }

    private String encode(List<ResolvedSheet> value) {
        try {
            return json.writeValueAsString(value);
        } catch (JsonProcessingException error) {
            throw new IllegalStateException("Could not store Excel bindings", error);
        }
    }

    private List<ResolvedSheet> read(String value) {
        try {
            return json.readValue(value, new TypeReference<>() {});
        } catch (JsonProcessingException error) {
            throw new IllegalStateException("Could not load Excel bindings", error);
        }
    }
}
