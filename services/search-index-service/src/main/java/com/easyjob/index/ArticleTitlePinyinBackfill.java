package com.easyjob.index;

import co.elastic.clients.elasticsearch.ElasticsearchClient;
import co.elastic.clients.elasticsearch._types.ElasticsearchException;
import co.elastic.clients.elasticsearch.core.bulk.BulkOperation;
import co.elastic.clients.elasticsearch.core.search.Hit;
import co.elastic.clients.json.JsonData;
import com.easyjob.constants.ArticleTitlePinyinSchema;
import com.easyjob.dto.ArticleEsDTO;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.io.StringReader;
import java.time.Duration;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

@Component
final class ArticleTitlePinyinBackfill implements ApplicationRunner {
    private static final Logger LOG = LoggerFactory.getLogger(ArticleTitlePinyinBackfill.class);
    private static final int BATCH_SIZE = 200;
    private static final String KEEP_ALIVE = "2m";
    private static final String BACKFILL_SCRIPT = """
            if (ctx._source.title != params.article.title || ctx._source.%s != null) {
                ctx.op = 'noop';
            } else {
                ctx._source.putAll(params.pinyin);
            }
            """.formatted(ArticleTitlePinyinSchema.VERSION_FIELD);

    private final ElasticsearchClient client;

    ArticleTitlePinyinBackfill(ElasticsearchClient client) {
        this.client = client;
    }

    void ensureMapping() throws IOException, InterruptedException {
        // Blog creates the article index after its HTTP listener has started.
        long deadline = System.nanoTime() + Duration.ofSeconds(15).toNanos();
        while (true) {
            try {
                var result = client.indices().putMapping(m -> m.index(ArticleTextIndex.INDEX_NAME)
                        .withJson(new StringReader(ArticleTitlePinyinSchema.MAPPING)));
                if (!result.acknowledged()) {
                    throw new IndexingException("Elasticsearch did not acknowledge the article pinyin mapping");
                }
                return;
            } catch (ElasticsearchException error) {
                if (!"index_not_found_exception".equals(error.error().type()) || System.nanoTime() - deadline >= 0) {
                    throw error;
                }
                Thread.sleep(Duration.ofMillis(250));
            }
        }
    }

    @Override
    public void run(ApplicationArguments args) throws IOException {
        String scrollId = null;
        int updated = 0;
        try {
            var first = client.search(s -> s.index(ArticleTextIndex.INDEX_NAME)
                    .size(BATCH_SIZE).scroll(t -> t.time(KEEP_ALIVE))
                    .sort(sort -> sort.field(f -> f.field("_doc")))
                    .source(source -> source.filter(filter -> filter.includes("title")))
                    .query(q -> q.bool(b -> b.mustNot(m -> m.exists(e -> e.field(ArticleTitlePinyinSchema.VERSION_FIELD))))),
                    ArticleEsDTO.class);
            scrollId = first.scrollId();
            List<Hit<ArticleEsDTO>> hits = first.hits().hits();
            while (!hits.isEmpty()) {
                if (scrollId == null) {
                    throw new IndexingException("Missing Elasticsearch scroll ID for article pinyin backfill");
                }
                updated += write(hits);
                String cursor = scrollId;
                var next = client.scroll(s -> s.scrollId(cursor).scroll(t -> t.time(KEEP_ALIVE)), ArticleEsDTO.class);
                scrollId = next.scrollId() == null ? cursor : next.scrollId();
                hits = next.hits().hits();
            }
        } finally {
            if (scrollId != null) {
                String cursor = scrollId;
                try {
                    client.clearScroll(s -> s.scrollId(cursor));
                } catch (IOException | ElasticsearchException error) {
                    LOG.warn("Could not clear article pinyin scroll", error);
                }
            }
        }
        LOG.info("Article title pinyin backfill updated {} documents", updated);
    }

    private int write(List<Hit<ArticleEsDTO>> hits) throws IOException {
        var result = client.bulk(b -> b.operations(hits.stream().map(this::update).toList()));
        int updated = 0;
        for (var item : result.items()) {
            if (item.error() != null && !"document_missing_exception".equals(item.error().type())) {
                throw new IndexingException("Article pinyin backfill failed for " + item.id() + ": " + item.error().type());
            }
            if ("updated".equals(item.result())) {
                updated++;
            }
        }
        return updated;
    }

    private BulkOperation update(Hit<ArticleEsDTO> hit) {
        String title = hit.source() == null ? null : hit.source().getTitle();
        ArticleTitlePinyin pinyin = ArticleTitlePinyin.fromTitle(title);
        Map<String, String> article = new HashMap<>();
        article.put("title", title);
        return BulkOperation.of(op -> op.update(u -> u.index(ArticleTextIndex.INDEX_NAME).id(hit.id())
                .retryOnConflict(3).action(a -> a.script(s -> s.source(BACKFILL_SCRIPT)
                        .params("article", JsonData.of(article))
                        .params("pinyin", JsonData.of(Map.of(
                                ArticleTitlePinyinSchema.FULL, pinyin.full(),
                                ArticleTitlePinyinSchema.INITIALS, pinyin.initials(),
                                ArticleTitlePinyinSchema.VERSION_FIELD, ArticleTitlePinyinSchema.VERSION)))))));
    }
}
