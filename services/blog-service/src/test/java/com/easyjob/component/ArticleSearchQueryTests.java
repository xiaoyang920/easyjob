package com.easyjob.component;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ArticleSearchQueryTests {
    @Test
    void preservesTheOriginalQueryAndNormalizesPinyinAlternatives() {
        var alternatives = ArticleSearchQuery.create("Huǎn Cún").disMax().queries();
        assertEquals("Huǎn Cún", alternatives.getFirst().bool().must().getFirst().multiMatch().query());
        assertTrue(alternatives.getFirst().bool().should().getFirst().isMatchAll());
        assertEquals("huancun", alternatives.get(1).constantScore().filter().term().value().stringValue());
        assertEquals("titlePinyinInitials", alternatives.get(2).constantScore().filter().term().field());
        assertEquals("huancun", alternatives.get(3).constantScore().filter().prefix().value());
    }

    @Test
    void keepsChineseQueriesTechnicalPunctuationAndShortAcronymsOnTheOriginalPath() {
        for (String query : new String[]{"缓存穿透", "ES", "C++", "Redis 缓存"}) {
            assertTrue(ArticleSearchQuery.create(query).isMultiMatch());
        }
        assertTrue(ArticleSearchQuery.create("").isMatchAll());
        assertEquals("nv", com.easyjob.constants.ArticleTitlePinyinSchema.normalize("nǚ"));
    }
}
