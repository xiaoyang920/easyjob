package com.easyjob.media.service;

import com.easyjob.media.mapper.MediaMapper;
import com.easyjob.media.model.IndexVideo;
import com.easyjob.media.model.ChannelVideo;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.Base64;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/** The DB dirty flag commits with the review decision. ES is a rebuildable public projection. */
@Component
public class VideoSearch {
    private static final Logger LOG = LoggerFactory.getLogger(VideoSearch.class);
    private static final int BATCH = 12;
    private static final String INDEX = "/easyjob-videos-v1";
    private static final String MAPPING = """
        {"settings":{"number_of_shards":1,"number_of_replicas":0},"mappings":{"dynamic":"strict","properties":{
          "id":{"type":"keyword"},"author":{"type":"keyword"},"topic":{"type":"keyword"},
          "title":{"type":"text","analyzer":"ik_max_word","search_analyzer":"ik_smart"},
          "summary":{"type":"text","analyzer":"ik_max_word","search_analyzer":"ik_smart"},
          "tags":{"type":"text","analyzer":"ik_max_word","search_analyzer":"ik_smart"},
          "segments":{"type":"nested","properties":{
            "startSec":{"type":"double"},"endSec":{"type":"double"},"kind":{"type":"keyword"},
            "text":{"type":"text","analyzer":"ik_max_word","search_analyzer":"ik_smart"}
          }},
          "published":{"type":"long"},"views":{"type":"long"},"revision":{"type":"long"}
        }}}
        """;
    private final HttpClient client = HttpClient.newBuilder().connectTimeout(Duration.ofMillis(600)).build();
    private final ObjectMapper json;
    private final MediaMapper mapper;
    private final String url;
    private final String auth;
    private volatile boolean ready;
    private long nextCheck;
    private long retryAfter;

    public VideoSearch(MediaMapper mapper, ObjectMapper json, @Value("${MEDIA_ES_URL:}") String url,
                       @Value("${MEDIA_ES_USERNAME:}") String user, @Value("${MEDIA_ES_PASSWORD:}") String password) {
        this.json = json;
        this.mapper = mapper;
        this.url = url.replaceAll("/+$", "");
        this.auth = user.isBlank() ? null : "Basic " + Base64.getEncoder()
                .encodeToString((user + ":" + password).getBytes(StandardCharsets.UTF_8));
    }

    private HttpResponse<String> send(String method, String path, String body) throws IOException, InterruptedException {
        var builder = HttpRequest.newBuilder(URI.create(url + INDEX + path))
                .timeout(Duration.ofMillis(path.equals("/_search") ? 1200 : 5000))
                .header("Content-Type", path.startsWith("/_bulk") ? "application/x-ndjson" : "application/json");
        if (auth != null) builder.header("Authorization", auth);
        var response = client.send(builder.method(method, body == null ? HttpRequest.BodyPublishers.noBody()
                : HttpRequest.BodyPublishers.ofString(body)).build(), HttpResponse.BodyHandlers.ofString());
        if (response.statusCode() / 100 != 2 && !(method.equals("HEAD") && response.statusCode() == 404))
            throw new IOException("Elasticsearch HTTP " + response.statusCode());
        return response;
    }

    public record Matches(Map<String, Long> hits, long total, Map<String, Double> starts) {}

    /** A null result asks the caller to use the SQL fallback, distinct from zero matches. */
    public Matches query(String text, String topic, Long author, String sort, int offset, int limit) {
        var filters = filters(topic);
        if (author != null) filters.add(Map.of("term", Map.of("author", author.toString())));
        List<Object> clauses = List.of(
                Map.of("multi_match", Map.of("query", text, "fields", List.of("title^4", "tags^2", "summary"), "operator", "and")),
                Map.of("match_phrase", Map.of("title", Map.of("query", text, "boost", 5))),
                Map.of("term", Map.of("topic", text)),
                Map.of("nested", Map.of("path", "segments", "score_mode", "max",
                        "query", Map.of("match", Map.of("segments.text", Map.of("query", text, "operator", "and"))),
                        "inner_hits", Map.of("size", 1, "_source", false, "docvalue_fields", List.of("segments.startSec")))));
        List<Object> order = new ArrayList<>();
        if ("popular".equals(sort)) order.add(Map.of("views", "desc"));
        else if (!"latest".equals(sort)) order.add("_score");
        order.add(Map.of("published", "desc"));
        order.add(Map.of("id", "asc"));
        var query = Map.of("bool", Map.of("filter", filters, "should", clauses, "minimum_should_match", 1));
        return execute(query, order, offset, limit, true);
    }

    private static List<Object> filters(String topic) {
        List<Object> filters = new ArrayList<>();
        filters.add(Map.of("exists", Map.of("field", "published")));
        if (!topic.isEmpty()) filters.add(Map.of("term", Map.of("topic", topic)));
        return filters;
    }

    private static Map<String,Object> similar(String field, String text, int boost) {
        return Map.of("more_like_this", Map.of("fields", List.of(field), "like", text,
                "min_term_freq", 1, "min_doc_freq", 1, "max_query_terms", 16,
                "minimum_should_match", "1", "boost", boost));
    }

    /** Both feeds retain general candidates so sparse topics can be filled without mixing two page orders. */
    public Matches recommend(String topic, ChannelVideo related, int offset, int limit) {
        if (!ready || offset + limit > 10000) return null;
        var candidates = new LinkedHashMap<String,Object>();
        candidates.put("filter", filters(topic));
        if (related != null) {
            String analysis = mapper.recommendationText(related.id());
            String text = String.join(" ", related.title(), String.join(" ", related.getTags()),
                    related.summary() == null ? "" : related.summary(), analysis == null ? "" : analysis);
            candidates.put("must_not", Map.of("ids", Map.of("values", List.of(related.id()))));
            candidates.put("should", List.of(
                    similar("title", text, 4), similar("tags", text, 3), similar("summary", text, 2),
                    Map.of("nested", Map.of("path", "segments", "score_mode", "max",
                            "query", similar("segments.text", text, 1))),
                    Map.of("term", Map.of("topic", Map.of("value", related.topic(), "boost", 2)))));
        }
        // published is epoch seconds (long). Use a common hourly origin to stabilize adjacent page requests.
        long hour = (System.currentTimeMillis() / 3_600_000 + 1) * 3600;
        var functions = List.of(
                Map.of("field_value_factor", Map.of("field", "views", "modifier", "ln1p", "missing", 0), "weight", 0.5),
                Map.of("gauss", Map.of("published", Map.of("origin", hour, "scale", 7 * 86400, "decay", 0.5)), "weight", 3));
        var query = Map.of("function_score", Map.of("query", Map.of("bool", candidates), "functions", functions,
                "score_mode", "sum", "boost_mode", "sum", "max_boost", 7));
        return execute(query, List.of("_score", Map.of("published", "desc"), Map.of("id", "asc")), offset, limit, false);
    }

    private Matches execute(Object query, List<?> order, int offset, int limit, boolean count) {
        if (!ready || offset + limit > 10000) return null;
        try {
            var body = json.writeValueAsString(Map.of("query", query, "sort", order, "_source", List.of("revision"),
                    "track_total_hits", count, "from", offset, "size", limit));
            var data = json.readTree(send("POST", "/_search", body).body());
            if (data.path("timed_out").asBoolean() || data.path("_shards").path("failed").asInt() > 0) return null;
            if (!data.at("/hits/hits").isArray()) return null;
            Map<String,Long> hits = new LinkedHashMap<>();
            Map<String, Double> starts = new LinkedHashMap<>();
            for (JsonNode hit : data.required("hits").required("hits")) {
                String id = hit.required("_id").asText();
                var revision = hit.required("_source").required("revision");
                if (!revision.isIntegralNumber() || hits.put(id, revision.asLong()) != null) return null;
                var start = hit.at("/inner_hits/segments/hits/hits/0/fields/segments.startSec/0");
                if (start.isNumber()) starts.put(id, start.doubleValue());
            }
            return new Matches(hits, data.path("hits").path("total").path("value").asLong(), starts);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        } catch (IOException | IllegalArgumentException e) {
            LOG.warn("Video {} unavailable ({}), falling back to MySQL", count ? "search" : "recommendation", e.getClass().getSimpleName());
            ready = false;
        }
        return null;
    }

    @Scheduled(fixedDelayString = "${media.index-delay:3000}")
    public void sync() {
        mapper.purgeIndexedDeletes();
        if (url.isEmpty() || System.currentTimeMillis() < retryAfter) return;
        try {
            if (!ready || System.currentTimeMillis() >= nextCheck) {
                if (send("HEAD", "", null).statusCode() == 404) {
                    mapper.reindexVideos();
                    send("PUT", "", MAPPING);
                } else if (!json.readTree(send("GET", "/_mapping", null).body())
                        .path(INDEX.substring(1)).at("/mappings/properties/segments").has("properties")) {
                    var properties = json.readTree(MAPPING).at("/mappings/properties");
                    mapper.reindexVideos();
                    send("PUT", "/_mapping", json.writeValueAsString(Map.of("properties",
                            Map.of("tags", properties.get("tags"), "segments", properties.get("segments")))));
                }
                nextCheck = System.currentTimeMillis() + 60000;
            }
            var batch = mapper.indexBatch(BATCH);
            if (!batch.isEmpty()) {
                StringBuilder body = new StringBuilder();
                for (var item : batch) {
                    boolean visible = item.publishedAt() != null;
                    var action = Map.of("_id", item.id(), "version", item.indexVersion(), "version_type", "external_gte");
                    body.append(json.writeValueAsString(Map.of(visible ? "index" : "delete", action))).append('\n');
                    if (visible) body.append(json.writeValueAsString(Map.of("id", item.id(), "author", item.authorId(),
                            "title", item.title(), "summary", item.summary() == null ? "" : item.summary(),
                            "topic", item.topic(), "published", item.publishedAt(), "views", item.views(),
                            "revision", item.revision(),
                            "tags", item.tagsJson() == null ? List.of() : json.readTree(item.tagsJson()),
                            "segments", item.cuesJson() == null ? List.of() : json.readTree(item.cuesJson())))).append('\n');
                }
                var result = json.readTree(send("POST", "/_bulk?refresh=wait_for", body.toString()).body());
                var items = result.required("items");
                List<IndexVideo> succeeded = new ArrayList<>();
                for (int i = 0; i < batch.size(); i++) {
                    var item = batch.get(i);
                    var op = items.path(i).path(item.publishedAt() == null ? "delete" : "index");
                    int code = op.path("status").asInt();
                    if (code / 100 == 2 || (code == 404 && "not_found".equals(op.path("result").asText())))
                        succeeded.add(item);
                }
                if (!succeeded.isEmpty()) mapper.indexed(succeeded);
                if (succeeded.size() != batch.size()) throw new IOException("Partial video indexing failure");
            }
            ready = batch.size() < BATCH;
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        } catch (IOException | IllegalArgumentException e) {
            ready = false;
            retryAfter = System.currentTimeMillis() + 30000;
            LOG.warn("Video index unavailable ({}), falling back to MySQL", e.getMessage());
        }
    }
}
