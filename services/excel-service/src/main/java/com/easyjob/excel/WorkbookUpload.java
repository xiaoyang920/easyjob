package com.easyjob.excel;

import org.apache.poi.ss.usermodel.CellType;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;
import org.springframework.http.HttpStatus;
import org.springframework.web.server.ResponseStatusException;

import javax.xml.stream.XMLInputFactory;
import javax.xml.stream.XMLStreamConstants;
import javax.xml.stream.XMLStreamException;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Pattern;
import java.util.zip.ZipInputStream;

final class WorkbookUpload {
    static final int MAX_BYTES = 1024 * 1024;
    private static final int MAX_EXPANDED_BYTES = 20 * 1024 * 1024;
    private static final String WORKBOOK_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml";
    private static final Pattern PLACEHOLDER = Pattern.compile("(?<!\\\\)\\{([^{}\\r\\n]+)}");
    private static final Pattern KEY = Pattern.compile("[a-zA-Z][a-zA-Z0-9_]*");
    private static final Pattern UNSAFE_FORMULA = Pattern.compile(
            "\\[\\d+] | \\| | \\b(?:WEBSERVICE|HYPERLINK|RTD|CALL|REGISTER(?:\\.ID)?|STOCKHISTORY|IMAGE)\\s*\\(",
            Pattern.CASE_INSENSITIVE | Pattern.COMMENTS);
    private static final Set<String> FORMULAS = Set.of("f", "formula", "formula1", "formula2", "definedName",
            "calculatedColumnFormula", "totalsRowFormula");

    record Sheet(String name, String alias, List<String> fields, List<String> fixedFields) {}

    private WorkbookUpload() {}

    static List<Sheet> inspect(byte[] bytes) {
        if (bytes.length == 0 || bytes.length > MAX_BYTES) throw invalid("请上传不超过 1 MB 的 Excel 模板");
        try {
            checkPackage(bytes);
            try (var workbook = new XSSFWorkbook(new ByteArrayInputStream(bytes))) {
                if (!WORKBOOK_TYPE.equals(workbook.getPackagePart().getContentType())) {
                    throw invalid("请上传标准 .xlsx 文件");
                }
                if (workbook.getNumberOfSheets() < 1 || workbook.getNumberOfSheets() > 12) {
                    throw invalid("模板须包含 1 到 12 张工作表");
                }
                var sheets = new ArrayList<Sheet>();
                int cells = 0;
                for (var sheet : workbook) {
                    if (sheet.getLastRowNum() >= 5000) throw invalid("工作表超过 5000 行：" + sheet.getSheetName());
                    int lastContentRow = TemplateWorkbook.lastContentRow(sheet);
                    var fixedFields = new LinkedHashSet<String>();
                    var fields = new LinkedHashSet<String>();
                    String alias = null;
                    for (var row : sheet) {
                        cells += row.getPhysicalNumberOfCells();
                        if (cells > 50_000) throw invalid("模板的单元格数量超过限制");
                        for (var cell : row) {
                            if (cell.getCellType() != CellType.STRING) continue;
                            var matcher = PLACEHOLDER.matcher(cell.getStringCellValue());
                            while (matcher.find()) {
                                String[] key = matcher.group(1).split("\\.", -1);
                                if (key.length == 1 && TemplateReport.FIXED_FIELDS.stream().anyMatch(field -> field.code().equals(key[0]))) {
                                    fixedFields.add(key[0]);
                                } else if (key.length == 2 && KEY.matcher(key[0]).matches() && KEY.matcher(key[1]).matches()
                                        && row.getRowNum() == lastContentRow) {
                                    if (alias != null && !alias.equals(key[0])) {
                                        throw invalid("一个工作表只能有一个明细区：" + sheet.getSheetName());
                                    }
                                    alias = key[0];
                                    fields.add(key[1]);
                                } else {
                                    throw invalid("占位符无效或明细不在最后一行：" + sheet.getSheetName() + "!"
                                            + cell.getAddress().formatAsString());
                                }
                            }
                        }
                    }
                    sheets.add(new Sheet(sheet.getSheetName(), alias, List.copyOf(fields), List.copyOf(fixedFields)));
                }
                return sheets;
            }
        } catch (IOException | XMLStreamException error) {
            throw invalid("无法读取模板，请检查文件格式和内容");
        } catch (RuntimeException error) {
            if (error instanceof ResponseStatusException status) throw status;
            throw invalid("无法读取模板，请检查文件格式和内容");
        }
    }

    private static void checkPackage(byte[] bytes) throws IOException, XMLStreamException {
        int expanded = 0;
        Set<String> entries = new HashSet<>();
        try (var zip = new ZipInputStream(new ByteArrayInputStream(bytes))) {
            var buffer = new byte[8192];
            for (var entry = zip.getNextEntry(); entry != null; entry = zip.getNextEntry()) {
                String name = entry.getName().toLowerCase(Locale.ROOT);
                if (!entries.add(name) || entries.size() > 256 || name.startsWith("/") || name.contains("\\")
                        || List.of(name.split("/")).contains("..") || name.contains("vbaproject")
                        || name.startsWith("xl/externallinks/") || name.startsWith("xl/activex/")
                        || name.startsWith("xl/embeddings/") || name.startsWith("xl/querytables/")
                        || name.equals("xl/connections.xml")) {
                    throw invalid("模板包含宏、外部数据或不受支持的文件内容");
                }
                boolean inspectXml = name.endsWith(".xml") || name.endsWith(".rels");
                var xml = new ByteArrayOutputStream();
                for (int count; (count = zip.read(buffer)) != -1;) {
                    expanded += count;
                    if (expanded > MAX_EXPANDED_BYTES) throw invalid("模板解压后超过大小上限");
                    if (inspectXml) xml.write(buffer, 0, count);
                }
                if (inspectXml) checkXml(xml.toByteArray());
            }
        }
        if (!entries.contains("[content_types].xml")) throw invalid("请上传标准 .xlsx 文件");
    }

    private static void checkXml(byte[] bytes) throws XMLStreamException {
        var factory = XMLInputFactory.newDefaultFactory();
        factory.setProperty(XMLInputFactory.SUPPORT_DTD, false);
        factory.setProperty(XMLInputFactory.IS_SUPPORTING_EXTERNAL_ENTITIES, false);
        var reader = factory.createXMLStreamReader(new ByteArrayInputStream(bytes));
        try {
            while (reader.hasNext()) {
                int event = reader.next();
                if (event == XMLStreamConstants.DTD) throw invalid("模板包含不受支持的 XML 声明");
                if (event != XMLStreamConstants.START_ELEMENT) continue;
                if ("Relationship".equals(reader.getLocalName())
                        && "External".equalsIgnoreCase(reader.getAttributeValue(null, "TargetMode"))) {
                    throw invalid("模板包含外部链接");
                }
                if (FORMULAS.contains(reader.getLocalName()) && UNSAFE_FORMULA.matcher(reader.getElementText()).find()) {
                    throw invalid("模板包含外部引用或不受支持的公式");
                }
            }
        } finally {
            reader.close();
        }
    }

    static ResponseStatusException invalid(String message) {
        return new ResponseStatusException(HttpStatus.BAD_REQUEST, message);
    }
}
