package com.easyjob.excel;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.apache.poi.common.usermodel.HyperlinkType;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.server.ResponseStatusException;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

class WorkbookTemplateServiceTest {
    @TempDir Path directory;
    private final WorkbookTemplateService templates = new WorkbookTemplateService(mock(JdbcTemplate.class), new ObjectMapper());

    @Test
    void previewsDifferentDatasetsInTheirNamedSheets() throws Exception {
        byte[] bytes = templates.starter(TemplateReport.MONTHLY);
        var dataset = new ObjectMapper().valueToTree(TemplateReport.MONTHLY.dataset("daily"));
        assertEquals("date", dataset.path("fields").path(0).asText());
        assertFalse(dataset.has("columns"));
        try (var workbook = new XSSFWorkbook(new ByteArrayInputStream(bytes))) {
            var detail = workbook.getSheet("每日明细");
            assertEquals("日期", detail.getRow(1).getCell(0).getStringCellValue());
            assertEquals("新增用户", detail.getRow(1).getCell(2).getStringCellValue());
            assertEquals("{data.newUsers}", detail.getRow(2).getCell(2).getStringCellValue());
            assertEquals("快照时间", workbook.getSheet("月度汇总").getRow(1).getCell(0).getStringCellValue());
            assertEquals("累计阅读量", workbook.getSheet("热门文章").getRow(1).getCell(1).getStringCellValue());
        }
        var metadata = WorkbookUpload.inspect(bytes);
        assertEquals(List.of("月度汇总", "每日明细", "热门文章"), metadata.stream().map(WorkbookUpload.Sheet::name).toList());
        var bindings = List.of(new WorkbookTemplateService.Binding("热门文章", "topArticles"),
                new WorkbookTemplateService.Binding("每日明细", "daily"), new WorkbookTemplateService.Binding("月度汇总", "summary"));
        byte[] result = templates.preview(TemplateReport.MONTHLY, bytes, bindings);
        try (var workbook = new XSSFWorkbook(new ByteArrayInputStream(result))) {
            assertEquals("2026-01-01 至 2026-01-31 · 样例数据", workbook.getSheet("每日明细").getRow(0).getCell(0).toString());
            assertEquals("2026-01-02", workbook.getSheet("每日明细").getRow(3).getCell(0).toString());
            assertEquals("示例文章 1", workbook.getSheet("热门文章").getRow(2).getCell(0).toString());
            assertEquals(2, workbook.getSheet("月度汇总").getLastRowNum());
        }
    }

    @Test
    void rejectsAnIncompatibleDatasetOrUnknownWorksheet() throws Exception {
        byte[] bytes = templates.starter(TemplateReport.DAILY);
        var badDataset = List.of(new WorkbookTemplateService.Binding("每日明细", "topArticles"));
        var badSheet = List.of(new WorkbookTemplateService.Binding("不存在", "community-daily"));
        assertThrows(ResponseStatusException.class, () -> templates.resolve(TemplateReport.DAILY, bytes, badDataset));
        assertThrows(ResponseStatusException.class, () -> templates.resolve(TemplateReport.DAILY, bytes, badSheet));
    }

    @Test
    void rejectsExternalLinksAndAnOversizedOrInvalidFile() throws Exception {
        assertThrows(ResponseStatusException.class, () -> WorkbookUpload.inspect(new byte[WorkbookUpload.MAX_BYTES + 1]));
        assertThrows(ResponseStatusException.class, () -> WorkbookUpload.inspect(new byte[]{1, 2, 3}));
        try (var output = new ByteArrayOutputStream(); var workbook = new XSSFWorkbook()) {
            var cell = workbook.createSheet("日报").createRow(0).createCell(0);
            var link = workbook.getCreationHelper().createHyperlink(HyperlinkType.URL);
            link.setAddress("https://example.com");
            cell.setHyperlink(link);
            workbook.write(output);
            var error = assertThrows(ResponseStatusException.class, () -> WorkbookUpload.inspect(output.toByteArray()));
            assertTrue(error.getReason().contains("外部链接"));
        }
    }

    @Test
    void fillsAcrossPagesWithTrailingFormattedRowsAndUsesTheLocalizedSource() throws Exception {
        byte[] bytes;
        try (var workbook = new XSSFWorkbook(); var output = new ByteArrayOutputStream()) {
            var sheet = workbook.createSheet("日报");
            sheet.createRow(0).createCell(0).setCellValue("{source}");
            sheet.createRow(1).createCell(0).setCellValue("{data.date}");
            sheet.createRow(2).createCell(0).setCellValue("");
            var formatted = sheet.createRow(8);
            formatted.setZeroHeight(true);
            formatted.createCell(0).setCellStyle(workbook.createCellStyle());
            sheet.createRow(9).setHeight((short) 0);
            workbook.write(output);
            bytes = output.toByteArray();
        }
        var bindings = templates.resolve(TemplateReport.DAILY, bytes,
                List.of(new WorkbookTemplateService.Binding("日报", "community-daily")));
        var library = mock(WorkbookTemplateService.class);
        when(library.load("community-daily", 2)).thenReturn(new WorkbookTemplateService.Stored(bytes, bindings));
        var params = new ObjectMapper().createObjectNode().put("source", "business");
        LocalDate from = LocalDate.of(2026, 10, 1);
        var context = new ReportContext(params, 1, (code, offset, limit) -> new ReportContext.Page(List.of(
                Map.of("date", from.plusDays(offset).toString(), "newUsers", 0,
                        "newArticles", 0, "readingMillis", 0, "readingUsers", 0)), offset < 8 ? offset + 1 : null));
        Path target = directory.resolve("output.xlsx");
        assertEquals(9, new UploadedWorkbook(TemplateReport.DAILY, 2, 0, library).render(context, target));
        try (var input = Files.newInputStream(target); var workbook = new XSSFWorkbook(input)) {
            var sheet = workbook.getSheet("日报");
            assertEquals("真实业务", sheet.getRow(0).getCell(0).toString());
            for (int day = 0; day < 9; day++) {
                var row = sheet.getRow(day + 1);
                assertEquals(from.plusDays(day).toString(), row.getCell(0).toString());
                assertFalse(row.getZeroHeight(), "Hidden daily record at row " + row.getRowNum());
                assertTrue(row.getHeight() > 0, "Zero-height daily record at row " + row.getRowNum());
            }
        }
    }
}
