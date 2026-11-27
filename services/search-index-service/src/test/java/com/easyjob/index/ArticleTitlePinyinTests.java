package com.easyjob.index;

import org.junit.jupiter.api.Test;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ArticleTitlePinyinTests {
    @Test
    void generatesDistinctTitleAndChineseSegmentTerms() {
        var title = ArticleTitlePinyin.fromTitle("Ｒｅｄｉｓ：缓存穿透");
        assertEquals(List.of("huancunchuantou", "redishuancunchuantou"), title.full());
        assertEquals(List.of("hcct", "redishcct"), title.initials());
    }

    @Test
    void usesWordContextForCommonPolyphonicCharacters() {
        var title = ArticleTitlePinyin.fromTitle("重庆");
        assertEquals(List.of("chongqing"), title.full());
        assertEquals(List.of("cq"), title.initials());
    }

    @Test
    void returnsEmptyTermsForTitlesWithoutChineseCharacters() {
        assertTrue(ArticleTitlePinyin.fromTitle("Java 21").full().isEmpty());
        assertTrue(ArticleTitlePinyin.fromTitle(null).initials().isEmpty());
    }
}
