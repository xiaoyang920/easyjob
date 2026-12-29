package com.easyjob.media;

import com.easyjob.media.mapper.MediaMapper;
import com.easyjob.media.model.IndexVideo;
import com.easyjob.media.service.VideoSearch;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class VideoSearchTests {
    private final MediaMapper mapper = mock(MediaMapper.class);
    private final ObjectMapper json = new ObjectMapper();
    private final Map<String,String> requests = new ConcurrentHashMap<>();
    private final IndexVideo visible = new IndexVideo("one", 2, "7", "示例", "教程", null, 123L, 7, "[\"标签\"]",
            "[{\"startSec\":12.5,\"endSec\":14.0,\"kind\":\"speech\",\"text\":\"字幕测试\"}]");
    private final IndexVideo hidden = new IndexVideo("two", 3, "7", "不公开", "教程", "私密", null, 1, null, null);
    private HttpServer server;
    private VideoSearch search;
    private volatile boolean existing;
    private volatile String bulkResponse = """
            {"items":[{"index":{"status":201}},{"delete":{"status":404,"result":"not_found"}}]}
            """;
    private volatile String queryResponse = """
            {"hits":{"total":{"value":1},"hits":[{"_id":"one","_source":{"revision":2},"inner_hits":{"segments":{"hits":{"hits":[{"fields":{"segments.startSec":[12.5]}}]}}}}]}}
            """;

    @BeforeEach void start() throws Exception {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/easyjob-videos-v1", exchange -> {
            try (exchange) {
                String method = exchange.getRequestMethod();
                if (method.equals("HEAD")) {
                    exchange.sendResponseHeaders(existing ? 200 : 404, -1);
                    return;
                }
                String path = exchange.getRequestURI().getPath();
                requests.put(path, new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
                String response = path.endsWith("_bulk") ? bulkResponse : path.endsWith("_search") ? queryResponse : "{}";
                byte[] bytes = response.getBytes(StandardCharsets.UTF_8);
                exchange.sendResponseHeaders(200, bytes.length);
                exchange.getResponseBody().write(bytes);
            }
        });
        server.start();
        search = new VideoSearch(mapper, json, "http://127.0.0.1:" + server.getAddress().getPort(), "", "");
        when(mapper.indexBatch(12)).thenReturn(List.of(visible, hidden));
    }

    @AfterEach void stop() {
        server.stop(0);
    }

    @Test void rebuildAndQueryOnlyPublicRevisions() throws Exception {
        search.sync();
        verify(mapper).reindexVideos();
        verify(mapper).indexed(List.of(visible, hidden));
        assertTrue(requests.get("/easyjob-videos-v1").contains("ik_max_word"));
        String body = requests.get("/easyjob-videos-v1/_bulk");
        assertFalse(body.contains("不公开"));
        assertFalse(body.contains("私密"));
        assertTrue(body.contains("字幕测试"));
        assertTrue(body.contains("标签"));
        assertEquals(6, json.readTree(body.lines().toList().get(2)).get("delete").get("version").asInt());
        var result = search.query("示例", "教程", 7L, "popular", 0, 21);
        assertEquals(Map.of("one", 2L), result.hits());
        assertEquals(12.5, result.starts().get("one"));
        var query = json.readTree(requests.get("/easyjob-videos-v1/_search"));
        assertEquals("desc", query.at("/sort/0/views").asText());
        assertEquals("7", query.at("/query/bool/filter/2/term/author").asText());
        assertEquals("教程", query.at("/query/bool/filter/1/term/topic").asText());
        assertNull(search.query("示例", "", null, "latest", 9990, 21));
        queryResponse = "{\"timed_out\":true}";
        assertNull(search.query("示例", "", null, "latest", 0, 21));
    }

    @Test void recommendationsUseNumericDecayAndNestedSimilarityWithSmallCorpus() throws Exception {
        assertNull(search.recommend("",null,0,21));
        search.sync();
        assertNotNull(search.recommend("",null,20,21));
        var home = json.readTree(requests.get("/easyjob-videos-v1/_search"));
        assertEquals(20,home.path("from").asInt());
        assertEquals(21,home.path("size").asInt());
        assertEquals(604800,home.at("/query/function_score/functions/1/gauss/published/scale").asInt());
        assertFalse(home.path("track_total_hits").asBoolean());
        assertNull(search.recommend("",null,9980,21));
        var seed = new com.easyjob.media.model.ChannelVideo("seed","Redis","后端",null,1,0,10,false,"7",null,null);
        when(mapper.recommendationText("seed")).thenReturn("缓存");
        assertEquals(Map.of("one",2L),search.recommend("教程",seed,0,21).hits());
        var body = json.readTree(requests.get("/easyjob-videos-v1/_search")).at("/query/function_score/query/bool");
        assertEquals("教程",body.at("/filter/1/term/topic").asText());
        assertEquals("seed",body.at("/must_not/ids/values/0").asText());
        assertEquals(1,body.at("/should/0/more_like_this/min_doc_freq").asInt());
        assertEquals("segments",body.at("/should/3/nested/path").asText());
        assertTrue(body.at("/should/3/nested/query/more_like_this/like").asText().contains("缓存"));
    }

    @Test void timeoutFailedShardsAndBrokenResponsesDegradeToSql() {
        search.sync();
        for (String invalid : List.of("{\"timed_out\":true}", "{\"_shards\":{\"failed\":1}}","{}","invalid")) {
            queryResponse = invalid;
            assertNull(search.recommend("",null,0,21));
        }
    }

    @Test void upgradesAnExistingMetadataOnlyIndex() {
        existing = true;
        search.sync();
        verify(mapper).reindexVideos();
        String mapping = requests.get("/easyjob-videos-v1/_mapping");
        assertTrue(mapping.contains("nested"));
        assertTrue(mapping.contains("tags"));
        assertFalse(requests.containsKey("/easyjob-videos-v1"));
    }

    @Test void partialFailureKeepsOnlyFailedRowsForRetryAndFallsBack() {
        bulkResponse = "{\"items\":[{\"index\":{\"status\":429}},{\"delete\":{\"status\":200}}]}";
        search.sync();
        verify(mapper).indexed(List.of(hidden));
        assertNull(search.query("示例", "", null, "latest", 0, 21));
    }
}
