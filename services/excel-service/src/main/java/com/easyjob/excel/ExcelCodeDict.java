package com.easyjob.excel;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

enum ExcelCodeDict {
    STATISTICS_SOURCE(statisticsSourceLabels());

    private final Map<String, String> labelsByCode;
    private final Map<String, String> codesByLabel;
    private final List<String> labels;

    ExcelCodeDict(Map<String, String> labels) {
        labelsByCode = Map.copyOf(labels);
        this.labels = List.copyOf(labels.values());
        var reverse = new LinkedHashMap<String, String>();
        labels.forEach((code, label) -> {
            if (reverse.putIfAbsent(label.strip(), code) != null) {
                throw new IllegalArgumentException("Excel 字典中文标签重复：" + name() + " / " + label);
            }
        });
        codesByLabel = Map.copyOf(reverse);
    }

    String label(String code) {
        String label = labelsByCode.get(code);
        if (label == null) throw new IllegalArgumentException("Unknown Excel dictionary code: " + name());
        return label;
    }

    String code(String label) {
        String code = label == null ? null : codesByLabel.get(label.strip());
        if (code == null) throw new IllegalArgumentException("仅支持：" + String.join("、", labels));
        return code;
    }

    List<String> labels() {
        return labels;
    }

    private static Map<String, String> statisticsSourceLabels() {
        var labels = new LinkedHashMap<String, String>();
        labels.put("business", "真实业务");
        labels.put("evaluation", "评测样例");
        labels.put("all", "全部数据");
        return labels;
    }
}
