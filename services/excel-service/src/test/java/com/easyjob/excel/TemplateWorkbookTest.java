package com.easyjob.excel;

import org.apache.poi.xssf.usermodel.XSSFWorkbook;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.core.io.ByteArrayResource;

import java.io.ByteArrayOutputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.*;

class TemplateWorkbookTest {
    @TempDir Path directory;

    @Test
    void bindsNamedSheetsEvenWhenTheTemplateOrderChanges() throws Exception {
        var template = new ByteArrayOutputStream();
        try (var workbook = new XSSFWorkbook()) {
            workbook.createSheet("排名").createRow(0).createCell(0).setCellValue("{top.title}");
            var detail = workbook.createSheet("明细");
            detail.createRow(0).createCell(0).setCellValue("{source}");
            detail.createRow(1).createCell(0).setCellValue("{daily.count}");
            workbook.write(template);
        }
        var detail = new TemplateWorkbook.SheetBinding("明细", Map.of("source", "真实业务"), "daily", Set.of("count"),
                offset -> new ReportContext.Page(List.of(Map.of("count", offset + 1)), offset == 0 ? 1 : null));
        var top = new TemplateWorkbook.SheetBinding("排名", Map.of(), "top", Set.of("title"),
                offset -> new ReportContext.Page(List.of(), null));
        Path output = directory.resolve("bound.xlsx");
        assertEquals(2, TemplateWorkbook.write(output, new ByteArrayResource(template.toByteArray()), List.of(detail, top)));
        try (var stream = Files.newInputStream(output); var workbook = new XSSFWorkbook(stream)) {
            assertEquals("排名", workbook.getSheetName(0));
            assertEquals("", workbook.getSheet("排名").getRow(0).getCell(0).toString());
            assertEquals("真实业务", workbook.getSheet("明细").getRow(0).getCell(0).getStringCellValue());
            assertEquals(1, workbook.getSheet("明细").getRow(1).getCell(0).getNumericCellValue());
            assertEquals(2, workbook.getSheet("明细").getRow(2).getCell(0).getNumericCellValue());
        }
    }
}
