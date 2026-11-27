package com.easyjob.excel;

import com.alibaba.excel.EasyExcel;
import com.alibaba.excel.ExcelWriter;
import com.alibaba.excel.support.ExcelTypeEnum;
import com.alibaba.excel.write.handler.CellWriteHandler;
import com.alibaba.excel.write.handler.context.CellWriteHandlerContext;
import com.alibaba.excel.write.metadata.fill.FillWrapper;
import org.apache.poi.ss.usermodel.CellType;
import org.apache.poi.ss.usermodel.Sheet;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;
import org.springframework.core.io.Resource;

import java.io.IOException;
import java.io.OutputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.IntFunction;
import java.util.regex.Pattern;

final class TemplateWorkbook {
    private static final Pattern PLACEHOLDER = Pattern.compile("(?<!\\\\)\\{([a-zA-Z0-9_.]+)}");

    private TemplateWorkbook() {}

    record SheetBinding(String name, Map<String, Object> fixedValues, String alias, Set<String> fields,
                        IntFunction<ReportContext.Page> pages) {}

    private record TemplateSheet(int index, int lastContentRow) {}

    static int write(Path output, Resource template, List<SheetBinding> bindings) throws IOException {
        try (var stream = Files.newOutputStream(output)) {
            return write(stream, template, bindings);
        }
    }

    static int write(OutputStream output, Resource template, List<SheetBinding> bindings) throws IOException {
        Map<String, TemplateSheet> sheets = checkTemplate(template, bindings);
        int rowCount = 0;
        try (var input = template.getInputStream();
             ExcelWriter writer = EasyExcel.write(output).autoCloseStream(false).excelType(ExcelTypeEnum.XLSX)
                     .withTemplate(input).build()) {
            for (SheetBinding binding : bindings) {
                var templateSheet = sheets.get(binding.name());
                var builder = EasyExcel.writerSheet(templateSheet.index());
                if (binding.pages() != null) {
                    builder.registerWriteHandler(new CellWriteHandler() {
                        @Override public void afterCellDispose(CellWriteHandlerContext cell) {
                            var row = cell.getCell().getRow();
                            if (row.getRowNum() > templateSheet.lastContentRow()) {
                                if (row.getZeroHeight()) row.setZeroHeight(false);
                                if (row.getHeight() == 0) row.setHeight((short) -1);
                            }
                        }
                    });
                }
                var sheet = builder.build();
                if (!binding.fixedValues().isEmpty()) writer.fill(binding.fixedValues(), sheet);
                if (binding.pages() == null) continue;
                Integer offset = 0;
                while (offset != null) {
                    var page = binding.pages().apply(offset);
                    if (!page.rows().isEmpty()) {
                        writer.fill(new FillWrapper(binding.alias(), page.rows()), sheet);
                        rowCount = Math.addExact(rowCount, page.rows().size());
                    } else if (offset == 0) {
                        Map<String, String> blank = new HashMap<>();
                        for (String field : binding.fields()) blank.put(field, "");
                        writer.fill(new FillWrapper(binding.alias(), List.of(blank)), sheet);
                    }
                    offset = page.nextOffset();
                }
            }
        }
        return rowCount;
    }

    private static Map<String, TemplateSheet> checkTemplate(Resource template, List<SheetBinding> bindings) throws IOException {
        try (var input = template.getInputStream(); var workbook = new XSSFWorkbook(input)) {
            Map<String, TemplateSheet> sheets = new HashMap<>();
            for (SheetBinding binding : bindings) {
                int index = workbook.getSheetIndex(binding.name());
                if (index < 0 || sheets.containsKey(binding.name())) {
                    throw new IllegalStateException("Missing or duplicate template sheet: " + binding.name());
                }
                var sheet = workbook.getSheetAt(index);
                int lastContentRow = lastContentRow(sheet);
                sheets.put(binding.name(), new TemplateSheet(index, lastContentRow));
                Set<String> fixed = new HashSet<>();
                Set<String> fields = new HashSet<>();
                String prefix = binding.alias() + ".";
                for (var row : sheet) {
                    for (var cell : row) {
                        if (cell.getCellType() != CellType.STRING) continue;
                        var matcher = PLACEHOLDER.matcher(cell.getStringCellValue());
                        while (matcher.find()) {
                            String key = matcher.group(1);
                            if (binding.pages() != null && key.startsWith(prefix)
                                    && row.getRowNum() == lastContentRow) {
                                fields.add(key.substring(prefix.length()));
                            } else {
                                fixed.add(key);
                            }
                        }
                    }
                }
                if (!fixed.equals(binding.fixedValues().keySet()) || !fields.equals(binding.fields())) {
                    throw new IllegalStateException("Unexpected template fields in sheet: " + binding.name());
                }
            }
            return sheets;
        }
    }

    static int lastContentRow(Sheet sheet) {
        for (int index = sheet.getLastRowNum(); index >= sheet.getFirstRowNum(); index--) {
            var row = sheet.getRow(index);
            if (row == null) continue;
            for (var cell : row) {
                boolean containsData = switch (cell.getCellType()) {
                    case BLANK, _NONE -> false;
                    case STRING -> !cell.getStringCellValue().isBlank();
                    default -> true;
                };
                if (containsData) return index;
            }
        }
        return -1;
    }
}
