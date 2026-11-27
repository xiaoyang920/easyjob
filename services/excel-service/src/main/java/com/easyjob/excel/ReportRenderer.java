package com.easyjob.excel;

import java.io.IOException;
import java.nio.file.Path;

interface ReportRenderer {
    String code();
    int version();
    default int datasetVersion() { return 1; }
    default int retentionDays() { return 0; }
    int render(ReportContext context, Path output) throws IOException;
}
