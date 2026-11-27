package com.easyjob.excel;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.time.LocalDateTime;
import java.util.List;

@Mapper
public interface ExcelJobMapper {
    String probeQueue();
    String probeTemplates();
    void enqueue(@Param("jobNo") String jobNo, @Param("ownerId") long ownerId,
                 @Param("requestId") String requestId, @Param("reportCode") String reportCode,
                 @Param("reportVersion") int reportVersion, @Param("requestParams") String requestParams,
                 @Param("paramsHash") byte[] paramsHash, @Param("paramsJson") String paramsJson,
                 @Param("retentionDays") int retentionDays);
    ExcelJob byRequest(@Param("ownerId") long ownerId, @Param("requestId") String requestId);
    ExcelJob byOwner(@Param("jobNo") String jobNo, @Param("ownerId") long ownerId);
    ExcelJob byLease(@Param("jobNo") String jobNo, @Param("token") String token);
    List<String> candidates(@Param("maxAttempts") int maxAttempts);
    int claim(@Param("jobNo") String jobNo, @Param("token") String token,
              @Param("maxAttempts") int maxAttempts, @Param("leaseSeconds") int leaseSeconds);
    int renew(@Param("jobNo") String jobNo, @Param("token") String token, @Param("leaseSeconds") int leaseSeconds);
    int succeed(@Param("jobNo") String jobNo, @Param("token") String token,
                @Param("fileName") String fileName, @Param("rowCount") int rowCount);
    int fail(@Param("jobNo") String jobNo, @Param("token") String token,
             @Param("state") String state, @Param("error") String error, @Param("delay") int delay);
    List<ExcelJob> exhaustedCandidates(@Param("maxAttempts") int maxAttempts);
    int exhaust(@Param("jobNo") String jobNo, @Param("maxAttempts") int maxAttempts);
    record ExpiredResult(String jobNo, long ownerId, String fileName, LocalDateTime expiresAt) {}

    List<ExpiredResult> expiredResults(@Param("after") ExpiredResult after);
    void markPurged(@Param("jobNo") String jobNo);
}
