package com.easyjob.excel;

import java.time.LocalDate;

public record ExcelJob(String jobNo, long ownerId, String reportCode, int reportVersion,
                       byte[] paramsHash, String paramsJson, String status, int attempts, Long rowCount,
                       String fileName, String lastError, boolean expired) {
    public record View(String jobNo, String status, int attempts, Long rowCount, String error,
                       LocalDate from, LocalDate to, String source, String reportCode, int reportVersion,
                       boolean expired) {}
}
