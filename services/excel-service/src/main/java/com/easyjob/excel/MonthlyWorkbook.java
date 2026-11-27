package com.easyjob.excel;

import com.fasterxml.jackson.annotation.JsonProperty;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.apache.poi.ss.usermodel.CellStyle;
import org.apache.poi.ss.usermodel.HorizontalAlignment;
import org.apache.poi.ss.usermodel.Row;
import org.apache.poi.ss.util.CellRangeAddress;
import org.apache.poi.ss.util.CellReference;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.ClassPathResource;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.List;

@Component
final class MonthlyWorkbook implements ReportRenderer {
    private static final ClassPathResource TEMPLATE =
            new ClassPathResource("templates/community-monthly/v1/report.xlsx");
    private static final DateTimeFormatter CAPTURE_TIME = DateTimeFormatter.ofPattern("uuuu-MM-dd HH:mm:ss")
            .withZone(ZoneId.of("Asia/Shanghai"));
    private final int retentionDays;
    private final ObjectMapper json;

    MonthlyWorkbook(@Value("${easyjob.excel.monthly-retention-days:7}") int retentionDays, ObjectMapper json) {
        if (retentionDays < 1 || retentionDays > 365) throw new IllegalArgumentException("Invalid monthly retention");
        this.retentionDays = retentionDays;
        this.json = json;
    }

    @Override public String code() { return "community-monthly"; }
    @Override public int version() { return 1; }
    @Override public int retentionDays() { return retentionDays; }

    @Override
    public int render(ReportContext context, Path output) throws IOException {
        var summary = json.convertValue(context.readAll("summary", 1).getFirst(), MonthlySummary.class);
        var daily = context.readAll("daily", 31).stream().map(DailyWorkbook.Daily::fromRow).toList();
        var top = context.readAll("topArticles", 20).stream().map(row -> json.convertValue(row, TopArticle.class)).toList();
        try (var input = TEMPLATE.getInputStream(); var workbook = new XSSFWorkbook(input)) {
            var sheet = workbook.getSheet("运营月报");
            var styles = workbook.getSheet("样式");
            if (sheet == null || styles == null) throw new IllegalStateException("Missing monthly workbook template sheets");
            var detailStyle = RowStyle.from(styles.getRow(0));
            var totalStyle = RowStyle.from(styles.getRow(1));
            var sectionStyle = RowStyle.from(styles.getRow(2));
            var headingStyle = RowStyle.from(styles.getRow(3));
            var signatureStyle = RowStyle.from(styles.getRow(4));

            var parameters = context.parameters();
            sheet.getRow(1).getCell(0).setCellValue(parameters.required("from").asText() + " 至 "
                    + parameters.required("to").asText() + "  ·  "
                    + ExcelCodeDict.STATISTICS_SOURCE.label(parameters.required("source").asText()));
            var capturedAt = Instant.parse(summary.capturedAt());
            sheet.getRow(2).getCell(0).setCellValue("数据快照  " + CAPTURE_TIME.format(capturedAt) + "（北京时间）");

            final int detailStart = 5;
            int position = detailStart;
            for (var day : daily) {
                var row = detailStyle.create(sheet.createRow(position++));
                write(row, day.date().toString(), day.newUsers(), day.newArticles(), day.readingMillis() / 1000.0,
                        day.readingUsers());
            }
            var total = totalStyle.create(sheet.createRow(position++));
            total.getCell(0).setCellValue("月度合计");
            for (int column = 1; column <= 3; column++) {
                if (daily.isEmpty()) {
                    total.getCell(column).setCellValue(0);
                } else {
                    String letter = CellReference.convertNumToColString(column);
                    total.getCell(column).setCellFormula("SUM(" + letter + (detailStart + 1) + ":" + letter
                            + (detailStart + daily.size()) + ")");
                }
            }
            total.getCell(4).setCellValue(summary.readingUsers());

            int topSection = ++position;
            String topTitle = top.isEmpty() ? "热门文章（按累计阅读量）" : "累计阅读量 Top " + top.size() + "（快照时）";
            write(sectionStyle.create(sheet.createRow(position++)), topTitle);
            sheet.addMergedRegion(new CellRangeAddress(topSection, topSection, 0, 4));
            write(headingStyle.create(sheet.createRow(position++)), "排名", "文章", null, null, "累计阅读量");
            sheet.addMergedRegion(new CellRangeAddress(position - 1, position - 1, 1, 3));
            int rank = 1;
            for (var article : top) {
                var row = detailStyle.create(sheet.createRow(position++));
                write(row, rank++, article.title(), null, null, article.views());
                sheet.addMergedRegion(new CellRangeAddress(row.getRowNum(), row.getRowNum(), 1, 3));
            }
            if (top.isEmpty()) {
                var empty = detailStyle.create(sheet.createRow(position++));
                var centered = workbook.createCellStyle();
                centered.cloneStyleFrom(empty.getCell(0).getCellStyle());
                centered.setAlignment(HorizontalAlignment.CENTER);
                empty.getCell(0).setCellStyle(centered);
                write(empty, "暂无文章");
                sheet.addMergedRegion(new CellRangeAddress(empty.getRowNum(), empty.getRowNum(), 0, 4));
            }
            var signature = signatureStyle.create(sheet.createRow(position + 1));
            write(signature, "审核签字 ____________________");
            sheet.addMergedRegion(new CellRangeAddress(signature.getRowNum(), signature.getRowNum(), 0, 4));
            workbook.removeSheetAt(workbook.getSheetIndex(styles));
            workbook.setForceFormulaRecalculation(true);
            try (var stream = Files.newOutputStream(output)) {
                workbook.write(stream);
            }
        }
        return daily.size() + top.size();
    }

    private record MonthlySummary(@JsonProperty(required = true) String capturedAt,
                                  @JsonProperty(required = true) long readingUsers) {}

    private record TopArticle(String title, Long views) {}

    private static void write(Row row, Object... values) {
        for (int index = 0; index < values.length; index++) {
            var cell = row.getCell(index);
            if (values[index] instanceof Number number) cell.setCellValue(number.doubleValue());
            if (values[index] instanceof String value) cell.setCellValue(value);
        }
    }

    private record RowStyle(short height, List<CellStyle> cells) {
        static RowStyle from(Row row) {
            return new RowStyle(row.getHeight(), java.util.stream.IntStream.range(0, 5)
                    .mapToObj(index -> row.getCell(index).getCellStyle()).toList());
        }

        Row create(Row row) {
            row.setHeight(height);
            for (int index = 0; index < cells.size(); index++) row.createCell(index).setCellStyle(cells.get(index));
            return row;
        }
    }
}
