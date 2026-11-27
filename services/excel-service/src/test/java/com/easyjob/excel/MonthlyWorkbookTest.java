package com.easyjob.excel;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.apache.poi.ss.usermodel.HorizontalAlignment;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;
import java.util.stream.IntStream;

import static org.junit.jupiter.api.Assertions.*;

class MonthlyWorkbookTest {
    @TempDir Path directory;

    @ParameterizedTest
    @ValueSource(ints = {0, 5, 31})
    void writesBothDatasetsAndMovesFormulaAndSignature(int days) throws Exception {
        List<Map<String, Object>> daily = IntStream.range(0, days).mapToObj(day -> Map.<String, Object>of(
                "date", LocalDate.of(2026, 10, 1).plusDays(day).toString(), "newUsers", 2,
                "newArticles", 3, "readingMillis", 1250, "readingUsers", 1)).toList();
        List<Map<String, Object>> articles = IntStream.range(0, days == 0 ? 0 : 12)
                .mapToObj(i -> Map.<String, Object>of("title", "文章 " + i, "views", 100 - i)).toList();
        Map<String, List<Map<String, Object>>> datasets = Map.of("daily", daily, "topArticles", articles,
                "summary", List.of(Map.of("capturedAt", "2026-11-01T00:00:00Z", "readingUsers", 2)));
        var parameters = new ObjectMapper().readTree("{\"from\":\"2026-10-01\",\"to\":\"2026-10-31\",\"source\":\"all\"}");
        var context = new ReportContext(parameters, 10, (code, offset, limit) -> {
            var rows = datasets.get(code);
            int end = Math.min(rows.size(), offset + limit);
            return new ReportContext.Page(rows.subList(offset, end), end == rows.size() ? null : end);
        });
        Path output = directory.resolve("monthly.xlsx");
        assertEquals(days + articles.size(), new MonthlyWorkbook(7, new ObjectMapper()).render(context, output));
        try (var stream = Files.newInputStream(output); var workbook = new XSSFWorkbook(stream)) {
            assertEquals(1, workbook.getNumberOfSheets());
            assertTrue(workbook.getForceFormulaRecalculation());
            var sheet = workbook.getSheet("运营月报");
            var total = sheet.getRow(days + 5);
            assertEquals("月度合计", total.getCell(0).getStringCellValue());
            assertEquals(2, total.getCell(4).getNumericCellValue());
            if (days == 0) {
                assertEquals(0, total.getCell(1).getNumericCellValue());
                assertEquals("热门文章（按累计阅读量）", sheet.getRow(7).getCell(0).getStringCellValue());
                assertEquals("暂无文章", sheet.getRow(9).getCell(0).getStringCellValue());
                assertEquals(HorizontalAlignment.CENTER, sheet.getRow(9).getCell(0).getCellStyle().getAlignment());
                assertTrue(sheet.getMergedRegions().stream().anyMatch(region -> "A10:E10".equals(region.formatAsString())));
            } else {
                assertEquals("SUM(B6:B" + (days + 5) + ")", total.getCell(1).getCellFormula());
                var evaluator = workbook.getCreationHelper().createFormulaEvaluator();
                assertEquals(days * 2, evaluator.evaluate(total.getCell(1)).getNumberValue());
                assertEquals(days * 1.25, evaluator.evaluate(total.getCell(3)).getNumberValue());
                assertEquals("文章 11", sheet.getRow(days + 20).getCell(1).getStringCellValue());
            }
            assertEquals(7 + Math.max(1, articles.size()), sheet.getNumMergedRegions());
            int signatures = 0;
            for (var row : sheet) {
                for (var cell : row) if (cell.toString().startsWith("审核签字")) signatures++;
            }
            assertEquals(1, signatures);
            assertTrue(sheet.getRow(sheet.getLastRowNum()).getCell(0).toString().startsWith("审核签字"));
        }
    }
}
