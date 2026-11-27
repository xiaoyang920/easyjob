package com.easyjob.excel;

import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.stream.Collectors;

@Component
class ReportRegistry {
    private record Version(String code, int number) {}

    private final Map<Version, ReportRenderer> renderers;
    private final Map<String, ReportRenderer> latest;
    private final WorkbookTemplateService templates;

    ReportRegistry(List<ReportRenderer> renderers, WorkbookTemplateService templates) {
        this.templates = templates;
        this.renderers = renderers.stream().collect(Collectors.toUnmodifiableMap(
                item -> new Version(item.code(), item.version()), item -> item));
        this.latest = renderers.stream().collect(Collectors.toUnmodifiableMap(ReportRenderer::code,
                item -> item, (a, b) -> a.version() > b.version() ? a : b));
    }

    Optional<ReportRenderer> latest(String code) {
        ReportRenderer builtIn = latest.get(code);
        TemplateReport report = TemplateReport.find(code);
        if (builtIn == null || report == null) return Optional.ofNullable(builtIn);
        int version = templates.activeVersion(code);
        return Optional.of(version > builtIn.version()
                ? new UploadedWorkbook(report, version, builtIn.retentionDays(), templates) : builtIn);
    }

    ReportRenderer forJob(ExcelJob job) {
        ReportRenderer renderer = renderers.get(new Version(job.reportCode(), job.reportVersion()));
        if (renderer != null) return renderer;
        TemplateReport report = TemplateReport.find(job.reportCode());
        ReportRenderer builtIn = latest.get(job.reportCode());
        if (report == null || builtIn == null || job.reportVersion() <= builtIn.version()) {
            throw new IllegalStateException("Missing registered Excel report version");
        }
        return new UploadedWorkbook(report, job.reportVersion(), builtIn.retentionDays(), templates);
    }
}
