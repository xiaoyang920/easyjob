package com.easyjob.excel;

import com.fasterxml.jackson.databind.JsonNode;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

record ReportContext(JsonNode parameters, int pageSize, DatasetLoader datasets) {
    record Page(List<Map<String, Object>> rows, Integer nextOffset) {}

    @FunctionalInterface
    interface DatasetLoader {
        Page load(String code, int offset, int limit);
    }

    Page page(String code, int offset) {
        Page page = datasets.load(code, offset, pageSize);
        if (page == null || page.rows() == null || page.rows().size() > pageSize
                || (page.nextOffset() != null && (page.rows().isEmpty()
                || page.nextOffset() != Math.addExact(offset, page.rows().size())))) {
            throw new IllegalStateException("Invalid page for Excel dataset " + code);
        }
        return page;
    }

    List<Map<String, Object>> readAll(String code, int maxRows) {
        List<Map<String, Object>> rows = new ArrayList<>();
        Integer offset = 0;
        while (offset != null) {
            Page page = page(code, offset);
            if (page.rows().size() > maxRows - rows.size()) {
                throw new IllegalStateException("Excel dataset exceeded its row limit: " + code);
            }
            rows.addAll(page.rows());
            offset = page.nextOffset();
        }
        return rows;
    }
}
