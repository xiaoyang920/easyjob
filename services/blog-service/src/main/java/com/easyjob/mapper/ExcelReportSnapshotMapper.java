package com.easyjob.mapper;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.time.LocalDate;
import java.time.LocalDateTime;

@Mapper
public interface ExcelReportSnapshotMapper {
    record Snapshot(long ownerId, String reportCode, int version, LocalDate from,
                    LocalDate to, String source, String payload) {}

    Snapshot find(@Param("jobNo") String jobNo);

    Snapshot lock(@Param("jobNo") String jobNo);

    void reserve(@Param("jobNo") String jobNo, @Param("ownerId") long ownerId,
                 @Param("reportCode") String reportCode, @Param("reportVersion") int reportVersion,
                 @Param("from") LocalDate from, @Param("to") LocalDate to, @Param("source") String source);

    void save(@Param("jobNo") String jobNo, @Param("capturedAt") LocalDateTime capturedAt,
              @Param("payload") String payload);

    void purge(@Param("jobNo") String jobNo, @Param("ownerId") long ownerId);
}
