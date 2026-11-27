package com.easyjob.service;

import com.easyjob.exception.BusinessException;
import com.easyjob.mapper.AdminStatisticsMapper;
import com.easyjob.mapper.ExcelReportSnapshotMapper;
import com.easyjob.mapper.ExcelReportSnapshotMapper.Snapshot;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;

import java.sql.Date;
import java.time.Instant;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.YearMonth;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

@Service
public class MonthlyStatisticsExport {
    private static final String REPORT = "community-monthly";
    private static final Set<String> DATASETS = Set.of("summary", "daily", "topArticles");
    private final AdminStatisticsService statistics;
    private final AdminStatisticsMapper store;
    private final ExcelReportSnapshotMapper snapshots;
    private final ObjectMapper json;

    public MonthlyStatisticsExport(AdminStatisticsService statistics, AdminStatisticsMapper store,
                                   ExcelReportSnapshotMapper snapshots, ObjectMapper json) {
        this.statistics = statistics;
        this.store = store;
        this.snapshots = snapshots;
        this.json = json;
    }

    @Transactional(isolation = Isolation.REPEATABLE_READ)
    public List<JsonNode> dataset(UUID jobNo, long owner, int reportVersion, LocalDate from, LocalDate to, String source, String code) {
        statistics.requireExportPermission(owner);
        var range = statistics.monthlyExportRange(YearMonth.from(from), source);
        if (!range.from().equals(from) || !range.to().equals(to) || !DATASETS.contains(code)) {
            throw new BusinessException(400, "无效的运营月报数据集或日期");
        }
        String job = jobNo.toString();
        Snapshot snapshot = snapshots.find(job);
        if (snapshot == null || snapshot.payload() == null) {
            // Concurrent creators wait on the primary key, then read the committed row.
            snapshots.reserve(job, owner, REPORT, reportVersion, from, to, source);
            snapshot = snapshots.lock(job);
        }
        if (snapshot == null) throw new IllegalStateException("Missing monthly report snapshot after reservation");
        if (snapshot.ownerId() != owner || !REPORT.equals(snapshot.reportCode()) || snapshot.version() != reportVersion
                || !from.equals(snapshot.from()) || !to.equals(snapshot.to()) || !source.equals(snapshot.source())) {
            throw new BusinessException(403, "导出快照与任务不匹配");
        }
        JsonNode content;
        try {
            if (snapshot.payload() == null) {
                Instant capturedAt = Instant.now();
                content = collect(from, to, source, capturedAt);
                snapshots.save(job, LocalDateTime.ofInstant(capturedAt, ZoneOffset.UTC),
                        json.writeValueAsString(content));
            } else {
                content = json.readTree(snapshot.payload());
            }
        } catch (JsonProcessingException error) {
            throw new IllegalStateException("Could not store the monthly report snapshot", error);
        }
        JsonNode rows = content.required(code);
        if (!rows.isArray()) throw new IllegalStateException("Invalid monthly report dataset");
        List<JsonNode> result = new ArrayList<>(rows.size());
        rows.forEach(result::add);
        return result;
    }

    private JsonNode collect(LocalDate from, LocalDate to, String source, Instant capturedAt) {
        var daily = statistics.readDaily(from, to, source);
        Long distinctReaders = store.distinctReaders(Date.valueOf(from), Date.valueOf(to.plusDays(1)), source);
        var summary = Map.of("capturedAt", capturedAt.toString(),
                "readingUsers", distinctReaders == null ? 0L : distinctReaders);
        return json.valueToTree(Map.of("daily", daily, "summary", List.of(summary),
                "topArticles", store.topArticles(source)));
    }

    public void purge(UUID jobNo, long owner) {
        snapshots.purge(jobNo.toString(), owner);
    }
}
