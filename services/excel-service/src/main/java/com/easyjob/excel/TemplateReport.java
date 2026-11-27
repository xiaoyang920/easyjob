package com.easyjob.excel;

import com.fasterxml.jackson.annotation.JsonIgnore;
import com.fasterxml.jackson.annotation.JsonProperty;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;

enum TemplateReport {
    DAILY("community-daily", "社区每日统计", List.of(
            new Dataset("community-daily", "每日明细", dailyFields()))),
    MONTHLY("community-monthly", "社区运营月报", List.of(
            new Dataset("summary", "月度汇总", List.of(new Field("capturedAt", "快照时间"),
                    new Field("readingUsers", "有效阅读用户数"))),
            new Dataset("daily", "每日明细", dailyFields()),
            new Dataset("topArticles", "热门文章", List.of(new Field("title", "文章标题"),
                    new Field("views", "累计阅读量")))));

    static final List<Field> FIXED_FIELDS = List.of(new Field("from", "开始日期"), new Field("to", "结束日期"),
            new Field("source", "数据来源", ExcelCodeDict.STATISTICS_SOURCE));

    record Field(String code, String label, ExcelCodeDict dictType) {
        Field(String code, String label) {
            this(code, label, null);
        }

        Object display(Object value) {
            return dictType != null && value != null ? dictType.label(value.toString()) : value;
        }

        Object parse(Object raw) {
            return dictType != null && raw != null ? dictType.code(raw.toString()) : raw;
        }
    }

    record Dataset(String code, String label, @JsonIgnore List<Field> columns) {
        @JsonProperty("fields")
        List<String> fieldCodes() {
            return columns.stream().map(Field::code).toList();
        }

        Map<String, Object> cells(Map<String, Object> row) {
            var values = code.equals("daily") || code.equals("community-daily") ? DailyWorkbook.Daily.fromRow(row).cells() : row;
            var cells = new HashMap<String, Object>();
            for (var field : columns) {
                if (values.containsKey(field.code())) cells.put(field.code(), field.display(values.get(field.code())));
            }
            return cells;
        }
    }

    private static List<Field> dailyFields() {
        return List.of(new Field("date", "日期"), new Field("newArticles", "首次发布文章"),
                new Field("newUsers", "新增用户"), new Field("readingSeconds", "有效阅读秒数"),
                new Field("readingUsers", "有效阅读用户数"));
    }

    final String code;
    final String label;
    final List<Dataset> datasets;

    TemplateReport(String code, String label, List<Dataset> datasets) {
        this.code = code;
        this.label = label;
        this.datasets = datasets;
    }

    static TemplateReport find(String code) {
        return Stream.of(values()).filter(report -> report.code.equals(code)).findFirst().orElse(null);
    }

    Dataset dataset(String code) {
        return datasets.stream().filter(item -> item.code().equals(code)).findFirst().orElse(null);
    }
}
