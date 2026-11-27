package com.easyjob.component;

import co.elastic.clients.elasticsearch._types.query_dsl.Query;
import com.easyjob.constants.ArticleTitlePinyinSchema;
import com.easyjob.constants.ChineseSearchSchema;
import com.easyjob.utils.StringTools;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Pattern;

final class ArticleSearchQuery {
    private static final Pattern PINYIN_INPUT = Pattern.compile("[a-z][a-z0-9]+");

    private ArticleSearchQuery() {}

    static Query create(String keyword) {
        if (StringTools.isEmpty(keyword)) {
            return Query.of(q -> q.matchAll(all -> all));
        }
        Query text = Query.of(q -> q.multiMatch(m -> m.query(keyword).fields(ChineseSearchSchema.ARTICLE_FIELDS)));
        String pinyin = ArticleTitlePinyinSchema.normalize(keyword);
        if (pinyin.length() < 3 || pinyin.length() > ArticleTitlePinyinSchema.MAX_LENGTH
                || !PINYIN_INPUT.matcher(pinyin).matches()) {
            return text;
        }

        // Add the same point to every ordinary match while keeping every pinyin-only score below one.
        List<Query> alternatives = new ArrayList<>();
        alternatives.add(Query.of(q -> q.bool(b -> b.must(text)
                .should(s -> s.matchAll(all -> all)).minimumShouldMatch("0"))));
        alternatives.add(exact(ArticleTitlePinyinSchema.FULL, pinyin, 0.30f));
        alternatives.add(exact(ArticleTitlePinyinSchema.INITIALS, pinyin, 0.10f));
        if (pinyin.length() >= 4) {
            alternatives.add(Query.of(q -> q.constantScore(c -> c.boost(0.15f)
                    .filter(f -> f.prefix(p -> p.field(ArticleTitlePinyinSchema.FULL).value(pinyin))))));
        }
        return Query.of(q -> q.disMax(d -> d.queries(alternatives).tieBreaker(0.0)));
    }

    private static Query exact(String field, String value, float weight) {
        return Query.of(q -> q.constantScore(c -> c.boost(weight)
                .filter(f -> f.term(t -> t.field(field).value(value)))));
    }
}
