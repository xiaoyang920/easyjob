package com.easyjob.excel;

import org.junit.jupiter.api.Test;

import java.util.List;

import static org.junit.jupiter.api.Assertions.*;

class ExcelCodeDictTest {
    private final ExcelCodeDict dictionary = ExcelCodeDict.STATISTICS_SOURCE;

    @Test
    void exposesOrderedLabelsAndLooksUpCodesIgnoringSurroundingSpaces() {
        assertEquals(List.of("真实业务", "评测样例", "全部数据"), dictionary.labels());
        assertEquals("business", dictionary.code(" 真实业务 "));
        assertEquals("evaluation", dictionary.code("　评测样例　"));
        assertEquals("all", dictionary.code("全部数据"));
    }

    @Test
    void rejectsUnknownLabelsWithValidOptions() {
        var error = assertThrows(IllegalArgumentException.class, () -> dictionary.code("未知来源"));
        assertEquals("仅支持：真实业务、评测样例、全部数据", error.getMessage());
        assertThrows(IllegalArgumentException.class, () -> dictionary.code(" "));
    }

    @Test
    void parsesDictionaryFieldsAndKeepsOtherValuesForFieldValidation() {
        var source = new TemplateReport.Field("source", "数据来源", dictionary);
        for (String code : List.of("business", "evaluation", "all")) {
            assertEquals(code, source.parse(source.display(code)));
        }
        assertNull(source.parse(null));

        var count = new TemplateReport.Field("newUsers", "新增用户");
        assertEquals(42L, count.parse(42L));
        assertEquals("  保持原值  ", count.parse("  保持原值  "));
        assertNull(count.parse(null));
    }
}
