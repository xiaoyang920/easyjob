package com.easyjob.feed;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.apache.http.client.config.RequestConfig;
import org.elasticsearch.client.Request;
import org.elasticsearch.client.RestClient;
import org.springframework.stereotype.Component;
import java.io.IOException;
import java.util.*;

@Component
@RequiredArgsConstructor
@Slf4j
class FeedRecall {
    static final int LIMIT = 160;
    private final RestClient client;
    private final ObjectMapper json;

    private Map<String,Object> query(boolean video, Set<String> interests, long now) {
        var filter = video ? Map.of("exists",Map.of("field","published")) : Map.of("term",Map.of("status",1));
        var candidates = new LinkedHashMap<String,Object>();
        candidates.put("filter", filter);
        if (!interests.isEmpty()) {
            var fields = video ? List.of("title^4","tags^3","topic^2","summary") : List.of("title^4","tags^3","summary");
            candidates.put("should", Map.of("multi_match", Map.of("query", String.join(" ", interests),
                    "fields", fields, "type", "most_fields")));
        }
        String date = video ? "published" : "publishTime";
        var decay = video ? Map.of("origin",now,"scale",604800) : Map.of("origin","now/h","scale","7d");
        var boost = List.of(
                Map.of("field_value_factor",Map.of("field",video ? "views" : "viewCount","modifier","ln1p","missing",0),"weight",0.7),
                Map.of("gauss",Map.of(date,decay),"weight",3));
        var score = Map.of("query",Map.of("bool",candidates),"functions",boost,"score_mode","sum",
                "boost_mode","sum","max_boost",9);
        return Map.of("size",LIMIT,"timeout","800ms","track_total_hits",false,
                "_source",video ? List.of("revision") : false,"query",Map.of("function_score",score),
                "sort",List.of("_score",Map.of(date,"desc"),Map.of(video ? "id" : "articleId","asc")));
    }

    // Keep SQL fallback independent per index. Never forward any indexed display fields.
    Map<String,Map<String,Long>> retrieve(List<String> kinds, Set<String> interests, long now) {
        var result = new LinkedHashMap<String,Map<String,Long>>();
        try {
            var body = new StringBuilder();
            for (String kind : kinds) {
                boolean video = kind.equals("video");
                body.append(json.writeValueAsString(Map.of("index",video ? "easyjob-videos-v1" : "article"))).append('\n');
                body.append(json.writeValueAsString(query(video, interests, now))).append('\n');
            }
            var request = new Request("POST","/_msearch");
            request.setJsonEntity(body.toString());
            request.setOptions(request.getOptions().toBuilder().setRequestConfig(RequestConfig.custom()
                    .setConnectTimeout(500).setConnectionRequestTimeout(500).setSocketTimeout(1200).build()));
            try (var stream = client.performRequest(request).getEntity().getContent()) {
                var responses = json.readTree(stream).path("responses");
                for (int i = 0; i < kinds.size(); i++) {
                    String kind = kinds.get(i);
                    var hits = parse(responses.path(i), kind.equals("video"));
                    if (!hits.isEmpty()) result.put(kind, hits);
                }
            }
        } catch (IOException | RuntimeException e) {
            log.warn("Feed recall unavailable ({}), using SQL", e.getClass().getSimpleName());
        }
        return result;
    }

    static Map<String,Long> parse(JsonNode response, boolean video) {
        var rows = response.at("/hits/hits");
        if (response.has("error") || response.path("timed_out").asBoolean()
                || response.at("/_shards/failed").asInt() != 0 || !rows.isArray() || rows.size() > LIMIT) return Map.of();
        var hits = new LinkedHashMap<String,Long>();
        for (var hit : rows) {
            String id = hit.path("_id").asText("");
            var revision = hit.at("/_source/revision");
            if (video ? !id.matches("[a-f0-9]{32}") || !revision.isIntegralNumber()
                      : !id.matches("[1-9][0-9]{0,18}") || (id.length() == 19 && id.compareTo("9223372036854775807") > 0))
                return Map.of();
            if (hits.put(id, revision.asLong()) != null) return Map.of();
        }
        return hits;
    }
}
