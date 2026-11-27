package com.easyjob.excel;

import org.springframework.core.io.ClassPathResource;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.file.Path;
import java.time.LocalDate;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.IntFunction;

@Component
final class DailyWorkbook implements ReportRenderer {
    private static final ClassPathResource TEMPLATE =
            new ClassPathResource("templates/community-daily/v1/report.xlsx");
    private static final String SHEET = "每日统计";
    private static final String ALIAS = "daily";

    @Override public String code() { return "community-daily"; }
    @Override public int version() { return 1; }

    @Override
    public int render(ReportContext context, Path output) throws IOException {
        LocalDate from = LocalDate.parse(context.parameters().required("from").asText());
        LocalDate to = LocalDate.parse(context.parameters().required("to").asText());
        int days = Math.toIntExact(ChronoUnit.DAYS.between(from, to) + 1);
        return write(output, from, days, context.pageSize(), offset -> {
            ReportContext.Page page = context.page("community-daily", offset);
            if ((page.nextOffset() == null) != (offset + page.rows().size() == days)) {
                throw new IllegalStateException("Unexpected end of statistics data");
            }
            return page.rows().stream().map(Daily::fromRow).toList();
        });
    }

    record Daily(LocalDate date, long newUsers, long newArticles, long readingMillis, long readingUsers) {
        static Daily fromRow(Map<String, Object> row) {
            return new Daily(LocalDate.parse((String) row.get("date")),
                    ((Number) row.get("newUsers")).longValue(), ((Number) row.get("newArticles")).longValue(),
                    ((Number) row.get("readingMillis")).longValue(), ((Number) row.get("readingUsers")).longValue());
        }

        Map<String, Object> cells() {
            return Map.of("date", date.toString(), "newUsers", newUsers, "newArticles", newArticles,
                    "readingSeconds", readingMillis / 1000.0, "readingUsers", readingUsers);
        }
    }

    static int write(Path output, LocalDate from, int days, int pageSize,
                     IntFunction<List<Daily>> loadPage) throws IOException {
        var fields = Set.copyOf(TemplateReport.DAILY.dataset("community-daily").fieldCodes());
        var binding = new TemplateWorkbook.SheetBinding(SHEET, Map.of(), ALIAS, fields, offset -> {
            List<Daily> page = loadPage.apply(offset);
            if (page == null || page.size() != Math.min(pageSize, days - offset)) {
                throw new IllegalStateException("Unexpected number of statistics rows");
            }
            for (int index = 0; index < page.size(); index++) {
                if (!from.plusDays(offset + index).equals(page.get(index).date())) {
                    throw new IllegalStateException("Statistics dates are out of order");
                }
            }
            int end = offset + page.size();
            return new ReportContext.Page(page.stream().map(Daily::cells).toList(), end < days ? end : null);
        });
        return TemplateWorkbook.write(output, TEMPLATE, List.of(binding));
    }
}
