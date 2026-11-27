package com.easyjob.excel;

import org.springframework.core.io.ByteArrayResource;

import java.io.IOException;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.BiFunction;

record UploadedWorkbook(TemplateReport report, int version, int retentionDays,
                        WorkbookTemplateService templates) implements ReportRenderer {
    @Override public String code() { return report.code; }

    @Override
    public int render(ReportContext context, Path output) throws IOException {
        var stored = templates.load(code(), version);
        Map<String, Object> fixed = new HashMap<>();
        for (var field : TemplateReport.FIXED_FIELDS) {
            fixed.put(field.code(), field.display(context.parameters().path(field.code()).asText()));
        }
        return TemplateWorkbook.write(output, new ByteArrayResource(stored.bytes()), bind(stored.bindings(), fixed, (code, offset) -> {
            var page = context.page(code, offset);
            return new ReportContext.Page(page.rows().stream().map(report.dataset(code)::cells).toList(), page.nextOffset());
        }));
    }

    static List<TemplateWorkbook.SheetBinding> bind(List<WorkbookTemplateService.ResolvedSheet> sheets,
                                                    Map<String, ?> values,
                                                    BiFunction<String, Integer, ReportContext.Page> pages) {
        return sheets.stream().map(binding -> {
            var sheet = binding.sheet();
            Map<String, Object> fixed = new HashMap<>();
            for (String key : sheet.fixedFields()) fixed.put(key, values.get(key));
            return new TemplateWorkbook.SheetBinding(sheet.name(), fixed, sheet.alias(), Set.copyOf(sheet.fields()),
                    binding.dataset() == null ? null : offset -> pages.apply(binding.dataset(), offset));
        }).toList();
    }
}
