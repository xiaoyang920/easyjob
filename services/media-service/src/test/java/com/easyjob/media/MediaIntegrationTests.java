package com.easyjob.media;

import com.easyjob.media.mapper.MediaMapper;
import com.easyjob.media.model.ChannelVideo;
import com.easyjob.media.model.MediaHashes;
import com.easyjob.media.service.VideoSearch;
import com.easyjob.media.service.impl.MediaServiceImpl;
import com.easyjob.media.service.MediaService;
import com.easyjob.media.storage.MediaStorage;
import com.easyjob.media.worker.TranscodeWorker;
import com.easyjob.security.IdentityTokens;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jose.jwk.gen.RSAKeyGenerator;
import jakarta.servlet.http.Cookie;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.amqp.core.AmqpAdmin;
import org.springframework.amqp.core.QueueInformation;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.HttpMethod;
import org.springframework.security.oauth2.jwt.JwtEncoder;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.request.MockHttpServletRequestBuilder;
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders;

import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.jdbc.core.JdbcTemplate;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.stream.IntStream;
import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {"spring.sql.init.mode=always",
        "spring.sql.init.schema-locations=file:../python-agent/migrations/074_media.sql,file:../python-agent/migrations/075_media_pipeline.sql,file:../python-agent/migrations/085_video_channel.sql,file:../python-agent/migrations/086_video_review_search.sql,file:../python-agent/migrations/087_video_submissions.sql,file:../python-agent/migrations/088_video_publication_status.sql,file:../python-agent/migrations/089_video_analysis.sql",
        "spring.cloud.nacos.discovery.enabled=false"})
@AutoConfigureMockMvc
@EnabledIfEnvironmentVariable(named="MEDIA_TEST_URL", matches="jdbc:mysql://127[.]0[.]0[.]1:[0-9]+/easyjob_media_test[?].+")
class MediaIntegrationTests {
    private static final String BASE = "/api/media";
    private static final String QUEUE = "test.media." + UUID.randomUUID();
    @TempDir static Path root;
    private static JwtEncoder signer;
    @Autowired MockMvc http;
    @Autowired ObjectMapper json;
    @Autowired MediaMapper mapper;
    @Autowired TranscodeWorker worker;
    @Autowired MediaStorage storage;
    @Autowired JdbcTemplate sql;
    @Autowired org.springframework.data.redis.core.StringRedisTemplate redis;
    @LocalServerPort int port;

    @DynamicPropertySource
    static void configure(DynamicPropertyRegistry config) throws Exception {
        RSAKey key = new RSAKeyGenerator(2048).keyID("fixture").generate();
        signer = IdentityTokens.encoder(key);
        Path publicKey = root.resolve("gateway.json");
        Files.writeString(publicKey, key.toPublicJWK().toJSONString());
        config.add("media.gateway-key", publicKey::toString);
        config.add("media.data", root::toString);
        config.add("media.queue", () -> QUEUE);
        config.add("spring.datasource.url", () -> System.getenv("MEDIA_TEST_URL"));
        config.add("spring.datasource.username", () -> System.getenv("MEDIA_TEST_USER"));
        config.add("spring.datasource.password", () -> System.getenv("MEDIA_TEST_PASSWORD"));
    }

    @AfterAll
    static void removeQueue(@Autowired AmqpAdmin admin) {
        admin.deleteQueue(QUEUE);
        admin.deleteQueue(QUEUE + ".dead");
        admin.deleteQueue(QUEUE + ".analysis");
    }

    private MockHttpServletRequestBuilder api(HttpMethod method, String path, String owner) {
        IdentityTokens.Principal principal = owner == null ? IdentityTokens.Principal.guest()
                : new IdentityTokens.Principal(owner, "a".repeat(64), 1, "9".equals(owner) ? List.of("2") : List.of());
        String token = IdentityTokens.issue(signer, "fixture", "easyjob-gateway", "easyjob-media",
                IdentityTokens.INTERNAL, principal, 15, method.name(), BASE + path, "test");
        return MockMvcRequestBuilders.request(method, BASE + path).header(IdentityTokens.HEADER, token);
    }

    private void verifyPublication(String id) throws Exception {
        String path = "/" + id + "/publication";
        String detail = "/videos/" + id;
        String prefix = "/" + id + "/content/";
        byte[] body = json.writeValueAsBytes(Map.of("title", "公开示例", "topic", "教程", "summary", "测试"));
        http.perform(api(HttpMethod.GET, detail, null)).andExpect(status().isNotFound());
        http.perform(api(HttpMethod.PUT, path, null).contentType("application/json").content(body))
                .andExpect(status().isUnauthorized());
        http.perform(api(HttpMethod.PUT, path, "8").contentType("application/json").content(body))
                .andExpect(status().isNotFound());
        http.perform(api(HttpMethod.PUT, path, "7").contentType("application/json").content(body))
                .andExpect(status().isOk());
        http.perform(api(HttpMethod.GET, detail, null)).andExpect(status().isNotFound());
        http.perform(api(HttpMethod.GET, prefix + "cover", null)).andExpect(status().isForbidden());
        http.perform(api(HttpMethod.GET, "/videos", null).param("authorId", "7"))
                .andExpect(jsonPath("$.data.total").value(0));
        String review = "/admin/reviews/" + id;
        http.perform(api(HttpMethod.GET, "/admin/reviews", "8")).andExpect(status().isForbidden());
        http.perform(api(HttpMethod.GET, "/admin/reviews", "9"))
                .andExpect(jsonPath("$.data.items[0].reviewVersion").value(1));
        String cookie = http.perform(api(HttpMethod.POST, review + "/play", "9").param("version","1"))
                .andExpect(status().isOk()).andReturn().getResponse().getHeader("Set-Cookie");
        var preview = new jakarta.servlet.http.Cookie("ej_media",cookie.split(";")[0].split("=")[1]);
        http.perform(api(HttpMethod.GET, prefix + "cover", null).cookie(preview)).andExpect(status().isOk());
        http.perform(api(HttpMethod.PUT, path, "7").contentType("application/json").content(body))
                .andExpect(status().isOk());
        http.perform(api(HttpMethod.GET, prefix + "cover", null).cookie(preview)).andExpect(status().isForbidden());
        for (int version : List.of(1,2)) {
            http.perform(api(HttpMethod.POST, review, "9").contentType("application/json")
                    .content(json.writeValueAsBytes(Map.of("version",version,"action","approve"))))
                    .andExpect(status().is(version == 1 ? 409 : 200));
        }
        var published = mapper.indexBatch(12).stream().filter(row -> row.id().equals(id)).findFirst().orElseThrow();
        assertThat(published.publishedAt()).isNotNull();
        assertThat(mapper.videos("", "", "relevance", 0, 21, null, null, Map.of(id, 3L))).hasSize(1);
        assertThat(mapper.videos("", "", "relevance", 0, 21, null, null, Map.of(id, 1L))).isEmpty();
        http.perform(api(HttpMethod.POST, detail + "/view", null)).andExpect(status().isOk());
        mapper.indexed(List.of(published));
        assertThat(mapper.indexBatch(12)).anyMatch(row -> row.id().equals(id) && row.views() == 1);
        http.perform(api(HttpMethod.GET, "/videos", null).param("authorId","7").param("sort","recommend"))
                .andExpect(jsonPath("$.data.total").value(1));
        http.perform(api(HttpMethod.GET, "/videos", null).param("relatedTo",id))
                .andExpect(jsonPath("$.data.items").isEmpty());
        http.perform(api(HttpMethod.GET, "/videos", null).param("q", "公开").param("topic", "教程"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.items[0].id").value(id))
                .andExpect(jsonPath("$.data.items[0].views").value(1))
                .andExpect(jsonPath("$.data.items[0].authorId").value("7"))
                .andExpect(jsonPath("$.data.items[0].coverUrl").value(BASE + prefix + "cover"))
                .andExpect(jsonPath("$.data.items[0].playbackUrl").value(BASE + prefix + "master.m3u8"))
                .andExpect(jsonPath("$.data.items[0].name").doesNotExist());
        String history = "feed:watched:71";
        assertThat(redis.opsForZSet().score(history, id)).isNull();
        for (int i=0; i<2; i++) http.perform(api(HttpMethod.POST, detail + "/view", "71")).andExpect(status().isOk());
        assertThat(redis.opsForZSet().score(history, id)).isNotNull();
        assertThat(redis.getExpire(history)).isBetween(1L, 2592000L);
        assertThat(redis.opsForZSet().score("feed:watched:72", id)).isNull();
        http.perform(api(HttpMethod.GET, prefix + "master.m3u8", null)).andExpect(status().isOk());
        http.perform(api(HttpMethod.GET, prefix + "v0.ts", null).header("Range", "bytes=0-187"))
                .andExpect(status().isPartialContent());
        http.perform(api(HttpMethod.POST, review, "9").contentType("application/json")
                .content(json.writeValueAsBytes(Map.of("version",3,"action","remove","reason","下架"))))
                .andExpect(status().isOk());
        http.perform(api(HttpMethod.GET, detail, null)).andExpect(status().isNotFound());
        var removed = mapper.indexBatch(12).stream().filter(row -> row.id().equals(id)).findFirst().orElseThrow();
        assertThat(removed.publishedAt()).isNull();
        assertThat(removed.title()).isNull();
        mapper.indexed(List.of(removed));
        assertThat(mapper.indexBatch(12)).noneMatch(row -> row.id().equals(id));
        http.perform(api(HttpMethod.PUT, path, "7").contentType("application/json").content(body))
                .andExpect(status().isOk());
        http.perform(api(HttpMethod.POST, review, "7").contentType("application/json")
                .content(json.writeValueAsBytes(Map.of("version",5,"action","approve"))))
                .andExpect(status().isForbidden());
        http.perform(api(HttpMethod.POST, review, "9").contentType("application/json")
                .content(json.writeValueAsBytes(Map.of("version",5,"action","reject","reason","请更换封面"))))
                .andExpect(status().isOk());
        http.perform(api(HttpMethod.GET, "/" + id, "7")).andExpect(jsonPath("$.data.reviewReason").value("请更换封面"));
        http.perform(api(HttpMethod.PUT, path, "7").contentType("application/json").content(body))
                .andExpect(status().isOk());
        http.perform(api(HttpMethod.POST, review, "9").contentType("application/json")
                .content(json.writeValueAsBytes(Map.of("version",7,"action","approve"))))
                .andExpect(status().isOk());
        http.perform(api(HttpMethod.DELETE, path, "8")).andExpect(status().isNotFound());
        http.perform(api(HttpMethod.DELETE, path, "7")).andExpect(status().isOk());
        http.perform(api(HttpMethod.GET, detail, null)).andExpect(status().isNotFound());
        http.perform(api(HttpMethod.POST, detail + "/view", null)).andExpect(status().isNotFound());
        for (String part : List.of("cover", "stream", "master.m3u8", "v0.ts")) {
            http.perform(api(HttpMethod.GET, prefix + part, null)).andExpect(status().isForbidden());
        }
    }

    @Test void adminCanReviewOwnVideoOncePerSubmittedVersion() throws Exception {
        String id = begin(100, "9");
        String review = "/admin/reviews/" + id;
        try {
            sql.update("UPDATE media_item SET kind='video',status='ready',duration=5,job_token=? WHERE id=?", "a".repeat(32), id);
            http.perform(api(HttpMethod.PUT, "/" + id + "/publication", "9").contentType("application/json")
                    .content(json.writeValueAsBytes(Map.of("title","管理员投稿","topic","教程"))))
                    .andExpect(status().isOk());
            byte[] decision = json.writeValueAsBytes(Map.of("version",1,"action","approve"));
            http.perform(api(HttpMethod.POST, review, "9").contentType("application/json").content(decision))
                    .andExpect(status().isOk());
            assertThat(mapper.reviewDetail(id).reviewerId()).isEqualTo("9");
            assertThat(mapper.reviewDetail(id).reviewStatus()).isEqualTo("approved");
            http.perform(api(HttpMethod.POST, review, "9").contentType("application/json").content(decision))
                    .andExpect(status().isConflict());
        } finally {
            sql.update("DELETE FROM media_item WHERE id=?", id);
        }
    }

    @Test void coverReturnsLockedDraftAndRemovalKeepsWorkingCopy() throws Exception {
        String id = begin(100);
        String draft = "/submissions/" + id, cover = "/" + id + "/cover", review = "/admin/reviews/" + id;
        try {
            sql.update("UPDATE media_item SET kind='video',status='ready',duration=5,job_token=? WHERE id=?", "a".repeat(32), id);
            var bytes = new java.io.ByteArrayOutputStream();
            javax.imageio.ImageIO.write(new java.awt.image.BufferedImage(64, 36,
                    java.awt.image.BufferedImage.TYPE_INT_RGB), "png", bytes);
            byte[] fields = json.writeValueAsBytes(Map.of("title","原稿","topic","教程"));
            http.perform(api(HttpMethod.PUT, draft, "7").param("editVersion","0").contentType("application/json")
                    .content(fields)).andExpect(jsonPath("$.data.publicationStatus").value("private"));
            http.perform(api(HttpMethod.PUT, cover, "7").content(bytes.toByteArray())).andExpect(status().isBadRequest());
            http.perform(api(HttpMethod.PUT, cover, "7").param("editVersion","0").content(bytes.toByteArray()))
                    .andExpect(status().isConflict());
            http.perform(api(HttpMethod.PUT, cover, "7").param("editVersion","1").contentType("image/png")
                    .content(bytes.toByteArray())).andExpect(status().isOk())
                    .andExpect(jsonPath("$.data.editVersion").value(2))
                    .andExpect(jsonPath("$.data.fields.title").value("原稿"))
                    .andExpect(jsonPath("$.data.state").value("draft"))
                    .andExpect(jsonPath("$.data.updatedAt").value(org.hamcrest.Matchers.greaterThan(1000000000000L)))
                    .andExpect(jsonPath("$.data.jobToken").doesNotExist());
            http.perform(api(HttpMethod.POST, draft + "/submit", "7").param("editVersion","2"))
                    .andExpect(jsonPath("$.data.publicationStatus").value("pending"));
            http.perform(api(HttpMethod.GET, review, "9"))
                    .andExpect(jsonPath("$.data.submittedAt").value(org.hamcrest.Matchers.greaterThan(1000000000000L)));
            http.perform(api(HttpMethod.POST, review, "9").contentType("application/json")
                    .content(json.writeValueAsBytes(Map.of("version",1,"action","approve")))).andExpect(status().isOk());
            long published = sql.queryForObject("SELECT published_at FROM media_item WHERE id=?", Long.class, id) * 1000;
            http.perform(api(HttpMethod.GET, "/videos/" + id, null)).andExpect(jsonPath("$.data.publishedAt").value(published));
            http.perform(api(HttpMethod.GET, "/" + id, "7")).andExpect(jsonPath("$.data.publishedAt").value(published))
                    .andExpect(jsonPath("$.data.jobToken").doesNotExist());
            http.perform(api(HttpMethod.PUT, draft, "7").param("editVersion","4").contentType("application/json")
                    .content(json.writeValueAsBytes(Map.of("title","保留修改","topic","教程"))))
                    .andExpect(jsonPath("$.data.state").value("draft"))
                    .andExpect(jsonPath("$.data.publicationStatus").value("published"))
                    .andExpect(jsonPath("$.data.publishedAt").value(published));
            http.perform(api(HttpMethod.POST, review, "9").contentType("application/json")
                    .content(json.writeValueAsBytes(Map.of("version",2,"action","remove","reason","请修改封面"))))
                    .andExpect(status().isOk());
            http.perform(api(HttpMethod.GET, review, "9")).andExpect(jsonPath("$.data.reviewStatus").value("rejected"))
                    .andExpect(jsonPath("$.data.publicationStatus").value("removed"))
                    .andExpect(jsonPath("$.data.reviewedAt").value(org.hamcrest.Matchers.greaterThan(1000000000000L)));
            http.perform(api(HttpMethod.GET, draft, "7")).andExpect(jsonPath("$.data.state").value("draft"))
                    .andExpect(jsonPath("$.data.publicationStatus").value("removed"))
                    .andExpect(jsonPath("$.data.publishedAt").isEmpty())
                    .andExpect(jsonPath("$.data.reviewReason").value("请修改封面"))
                    .andExpect(jsonPath("$.data.fields.title").value("保留修改"))
                    .andExpect(jsonPath("$.data.editVersion").value(6));
            http.perform(api(HttpMethod.DELETE, draft, "7").param("editVersion","5")).andExpect(status().isConflict());
            http.perform(api(HttpMethod.POST, draft + "/submit", "7").param("editVersion","6"))
                    .andExpect(jsonPath("$.data.publicationStatus").value("pending"));
            http.perform(api(HttpMethod.POST, review, "9").contentType("application/json")
                    .content(json.writeValueAsBytes(Map.of("version",4,"action","reject","reason","驳回"))))
                    .andExpect(status().isOk());
            http.perform(api(HttpMethod.GET, draft, "7")).andExpect(jsonPath("$.data.publicationStatus").value("rejected"));
        } finally {
            sql.update("DELETE FROM media_item WHERE id=?", id);
        }
    }

    @Test void videoDraftAndReviewAreSeparateFromPublicMetadata() throws Exception {
        String id = begin(100);
        String path = "/submissions/" + id;
        String review = "/admin/reviews/" + id;
        String detail = "/videos/" + id;
        byte[] fields = json.writeValueAsBytes(Map.of("title","公开版","topic","教程","tags",List.of("Java","入门")));
        try {
            http.perform(api(HttpMethod.GET, path, "8")).andExpect(status().isNotFound());
            http.perform(api(HttpMethod.PUT, path, "8").param("editVersion","0").contentType("application/json")
                    .content(fields)).andExpect(status().isNotFound());
            http.perform(api(HttpMethod.PUT, path, "7").param("editVersion","0").contentType("application/json")
                    .content("{}")).andExpect(status().isOk()).andExpect(jsonPath("$.data.state").value("draft"));
            http.perform(api(HttpMethod.POST, path + "/submit", "7").param("editVersion","1"))
                    .andExpect(status().isUnprocessableEntity());
            http.perform(api(HttpMethod.PUT, path, "7").param("editVersion","0").contentType("application/json")
                    .content(fields)).andExpect(status().isConflict());
            http.perform(api(HttpMethod.PUT, path, "7").param("editVersion","1").contentType("application/json")
                    .content(fields)).andExpect(jsonPath("$.data.editVersion").value(2));
            http.perform(api(HttpMethod.POST, path + "/submit", "7").param("editVersion","2"))
                    .andExpect(status().isConflict());
            sql.update("UPDATE media_item SET kind='video',status='ready',duration=1 WHERE id=?", id);
            http.perform(api(HttpMethod.PUT, "/" + id + "/publication", "7").contentType("application/json")
                    .content(json.writeValueAsBytes(Map.of("title","旧版投稿","topic","教程"))))
                    .andExpect(status().isConflict());
            http.perform(api(HttpMethod.POST, path + "/submit", "7").param("editVersion","2"))
                    .andExpect(jsonPath("$.data.state").value("pending"));
            http.perform(api(HttpMethod.DELETE, path, "7").param("editVersion","3")).andExpect(status().isConflict());
            http.perform(api(HttpMethod.PUT, path, "7").param("editVersion","3").contentType("application/json")
                    .content(fields)).andExpect(status().isConflict());
            http.perform(api(HttpMethod.GET, review, "8")).andExpect(status().isForbidden());
            http.perform(api(HttpMethod.GET, review, "9")).andExpect(jsonPath("$.data.tags[0]").value("Java"));
            http.perform(api(HttpMethod.POST, review, "9").contentType("application/json")
                    .content(json.writeValueAsBytes(Map.of("version",1,"action","approve")))).andExpect(status().isOk());
            http.perform(api(HttpMethod.PUT, path, "7").param("editVersion","4").contentType("application/json")
                    .content(json.writeValueAsBytes(Map.of("title","未公开草稿","topic","教程"))))
                    .andExpect(jsonPath("$.data.state").value("draft"));
            http.perform(api(HttpMethod.GET, path, "7")).andExpect(jsonPath("$.data.fields.title").value("未公开草稿"));
            http.perform(api(HttpMethod.GET, review, "9")).andExpect(jsonPath("$.data.title").value("公开版"));
            http.perform(api(HttpMethod.GET, detail, null)).andExpect(jsonPath("$.data.title").value("公开版"))
                    .andExpect(jsonPath("$.data.tags[1]").value("入门")).andExpect(jsonPath("$.data.tagsJson").doesNotExist());
            http.perform(api(HttpMethod.DELETE, path, "7").param("editVersion","5"))
                    .andExpect(jsonPath("$.data.state").value("approved"));
            http.perform(api(HttpMethod.POST, path + "/withdraw", "7").param("editVersion","6"))
                    .andExpect(jsonPath("$.data.state").value("withdrawn"));
            http.perform(api(HttpMethod.GET, detail, null)).andExpect(status().isNotFound());
            http.perform(api(HttpMethod.DELETE, path, "7").param("editVersion","7"))
                    .andExpect(jsonPath("$.data.state").value("new"));
            http.perform(api(HttpMethod.GET, "/" + id, "7")).andExpect(status().isOk());
        } finally {
            sql.update("DELETE FROM media_item WHERE id=?", id);
        }
    }

    @Autowired com.easyjob.media.mapper.AnalysisMapper analyses;

    @Test
    void expiredAnalysisCannotOverwriteNewResult() throws Exception {
        String id = begin(1);
        sql.update("UPDATE media_item SET kind='video',status='ready',duration=20,ai_next=UNIX_TIMESTAMP()+300 WHERE id=?", id);
        try {
            assertThat(analyses.claim(id, "old")).isOne();
            assertThat(analyses.claim(id, "another")).isZero();
            sql.update("UPDATE media_item SET ai_next=0 WHERE id=?", id);
            assertThat(analyses.expire()).isPositive();
            assertThat(analyses.claim(id, "new")).isOne();
            assertThat(analyses.finish(id, "old", "{}")).isZero();
            assertThat(analyses.finish(id, "new", "{\"segments\":[],\"_vectors\":{\"secret\":1}}")).isOne();
            http.perform(api(HttpMethod.GET, "/" + id + "/analysis", "7"))
                    .andExpect(jsonPath("$.data.status").value("ready")).andExpect(jsonPath("$.data._vectors").doesNotExist());
            http.perform(api(HttpMethod.GET, "/" + id + "/analysis", "8")).andExpect(status().isNotFound());
            http.perform(api(HttpMethod.GET, "/videos/" + id + "/analysis", null)).andExpect(status().isNotFound());
        } finally {
            http.perform(api(HttpMethod.DELETE, "/" + id, "7")).andExpect(status().isOk());
        }
        assertThat(analyses.read(id, 7L)).isNull();
    }

    // This optional smoke test uses an isolated ES and an MP4 speaking "search engine".
    @Test
    @EnabledIfEnvironmentVariable(named="VIDEO_AI_FIXTURE", matches=".+")
    void realSpeechToPublicSearchAndRevocation() throws Exception {
        byte[] bytes = Files.readAllBytes(Path.of(System.getenv("VIDEO_AI_FIXTURE")));
        String id = begin(bytes.length);
        var search = new com.easyjob.media.service.VideoSearch(mapper, json, "http://127.0.0.1:9200", "", "");
        String publicPath = "/videos/" + id + "/analysis", privatePath = "/" + id + "/analysis";
        String ask = "/" + id + "/ask";
        String question = "{\"question\":\"search engine\",\"atSec\":5}";
        try {
            http.perform(chunk(id, 0, bytes)).andExpect(status().isOk());
            await().atMost(Duration.ofSeconds(120)).until(() -> {
                var row = analyses.read(id, 7L);
                return row != null && row.status().equals("ready");
            });
            http.perform(api(HttpMethod.GET, privatePath, "7")).andExpect(jsonPath("$.data.segments[0].text").isNotEmpty())
                    .andExpect(jsonPath("$.data._vectors").doesNotExist());
            http.perform(api(HttpMethod.GET, publicPath, null)).andExpect(status().isNotFound());
            http.perform(api(HttpMethod.POST, ask, "8").contentType("application/json").content(question))
                    .andExpect(status().isNotFound());
            if ("true".equals(System.getenv("VIDEO_OCR_TEST"))) {
                http.perform(api(HttpMethod.POST, ask, "7").contentType("application/json")
                        .content("{\"question\":\"现在画面上写了什么\",\"atSec\":7}"))
                        .andExpect(jsonPath("$.data.frameUsed").value(true))
                        .andExpect(jsonPath("$.data.citations[0].startSec").value(7.0))
                        .andExpect(jsonPath("$.data.citations[0].text", org.hamcrest.Matchers.containsString("VIDEO")));
            }
            http.perform(api(HttpMethod.POST, "/" + id + "/article-preview", "7"))
                    .andExpect(jsonPath("$.data.draft.status").value(0)).andExpect(jsonPath("$.data.draft.content").isNotEmpty());
            assertThat(mapper.publication(7, id, "示例", "教程", "测试")).isOne();
            assertThat(mapper.decide(9, id, 1, "approve", "")).isOne();
            http.perform(api(HttpMethod.POST, ask, "8").contentType("application/json").content(question))
                    .andExpect(jsonPath("$.data.citations[0].startSec").isNumber());
            http.perform(api(HttpMethod.GET, publicPath, null)).andExpect(jsonPath("$.data.status").value("ready"));
            http.perform(api(HttpMethod.POST, "/" + id + "/article-preview", "8")).andExpect(status().isForbidden());
            search.sync();
            var result = search.query("search engine", "", null, "relevance", 0, 20);
            assertThat(result).isNotNull();
            assertThat(result.hits()).containsEntry(id, 2L);
            assertThat(result.starts()).containsKey(id);
            assertThat(mapper.decide(9, id, 2, "remove", "下架")).isOne();
            http.perform(api(HttpMethod.GET, publicPath, null)).andExpect(status().isNotFound());
            http.perform(api(HttpMethod.POST, ask, "8").contentType("application/json").content(question))
                    .andExpect(status().isNotFound());
            assertThat(mapper.videos("", "", "relevance", 0, 20, null, null, result.hits())).isEmpty();
            search.sync();
            assertThat(search.query("search engine", "", null, "relevance", 0, 20).hits()).isEmpty();
        } finally {
            http.perform(api(HttpMethod.DELETE, "/" + id, "7"));
        }
    }

    @Test
    @EnabledIfEnvironmentVariable(named="VIDEO_RECOMMENDATION_TEST", matches="true")
    void recommendationFeedsAgainstDisposableElasticsearch() throws Exception {
        var es = new VideoSearch(mapper, json, "http://127.0.0.1:9200", "", "");
        var service = new MediaServiceImpl(mapper, storage, null, es, null, "local");
        var ids = java.util.stream.IntStream.range(0, 24).mapToObj(i -> "%032x".formatted(90000+i)).toList();
        try {
            for (int i = 0; i < ids.size(); i++) {
                String title = switch (i) {
                    case 0 -> "Redis 缓存";
                    case 1 -> "Redis 锁";
                    case 2 -> "MySQL 索引";
                    case 3 -> "并发控制";
                    default -> "日常生活 " + i;
                };
                String cue = i == 0 || i == 3 ? "distributedmutex" : "other";
                String analysis = json.writeValueAsString(Map.of("segments", List.of(Map.of("kind", "ocr",
                        "text", cue, "startSec", 0, "endSec", 1))));
                sql.update("""
                    INSERT INTO media_item (id,owner_id,name,size,received,hashes,status,kind,created,duration,
                        review_status,review_version,published_at,video_title,video_topic,video_views,
                        video_index_dirty,ai_status,ai_result,video_tags)
                    VALUES (?,?,'fixture.mp4',1,1,'[]','ready','video',UNIX_TIMESTAMP(),10,
                        'approved',1,UNIX_TIMESTAMP()-?,?,?,?,TRUE,'ready',?,?)
                    """, ids.get(i), 90000+i, i == 4 ? 30*86400 : 0, title, i < 4 ? "后端" : "生活",
                        i == 4 || i == 5 ? 500 : 0, analysis, json.writeValueAsString(i < 2 ? List.of("Redis") : List.of()));
            }
            for (int i = 0; i < 4; i++) es.sync();
            var first = service.videos("", "", "", 1, null, null);
            var second = service.videos("", "", "recommend", 2, null, null);
            assertThat(first.source()).isEqualTo("elasticsearch");
            assertThat(second.source()).isEqualTo("elasticsearch");
            assertThat(first.items()).hasSize(20);
            assertThat(first.items().get(0).id()).isEqualTo(ids.get(5));
            assertThat(first.more()).isTrue();
            assertThat(second.more()).isFalse();
            assertThat(java.util.stream.Stream.concat(first.items().stream(), second.items().stream())
                    .map(ChannelVideo::id).toList()).containsExactlyInAnyOrderElementsOf(ids);

            var related = service.videos("", "后端", "recommend", 1, null, ids.get(0));
            assertThat(related.source()).isEqualTo("elasticsearch");
            assertThat(related.items()).extracting(ChannelVideo::id).containsExactly(ids.get(1), ids.get(3), ids.get(2));

            sql.update("UPDATE media_item SET published_at=NULL,review_status='private',review_version=2,video_index_dirty=TRUE WHERE id=?", ids.get(1));
            var stale = service.videos("", "后端", "recommend", 1, null, ids.get(0));
            assertThat(stale.source()).isEqualTo("mysql");
            assertThat(stale.items()).extracting(ChannelVideo::id).containsExactlyInAnyOrder(ids.get(2), ids.get(3));
            es.sync();
            var recovered = service.videos("", "后端", "recommend", 1, null, ids.get(0));
            assertThat(recovered.source()).isEqualTo("elasticsearch");
            assertThat(recovered.items()).extracting(ChannelVideo::id).containsExactly(ids.get(3), ids.get(2));
        } finally {
            for (String id : ids) sql.update("DELETE FROM media_item WHERE id=?", id);
        }
    }

    private String begin(int size) throws Exception {
        return begin(size, "7");
    }

    private String begin(int size, String user) throws Exception {
        String response = http.perform(api(HttpMethod.POST, "", user).contentType("application/json")
                        .content(json.writeValueAsBytes(Map.of("name", "样例.mp4", "size", size))))
                .andExpect(status().isOk()).andReturn().getResponse().getContentAsString();
        return json.readTree(response).path("data").path("id").asText();
    }

    private MockHttpServletRequestBuilder chunk(String id, int offset, byte[] data) {
        return api(HttpMethod.PUT, "/" + id + "/chunk", "7").param("offset", Integer.toString(offset))
                .header("X-Chunk-SHA256", MediaHashes.digest(data)).contentType("application/octet-stream").content(data);
    }

    @Test
    void authenticationQuotaAndResumablePrefix() throws Exception {
        http.perform(MockMvcRequestBuilders.get(BASE)).andExpect(status().isUnauthorized());
        http.perform(api(HttpMethod.GET, "", null)).andExpect(status().isUnauthorized());
        http.perform(api(HttpMethod.POST, "", "7").contentType("application/json").content("{\"name\":\"x\",\"size\":536870913}"))
                .andExpect(status().isUnprocessableEntity());
        byte[] first = new byte[MediaService.CHUNK_BYTES];
        String id = begin(first.length + 3);
        http.perform(api(HttpMethod.GET, "/" + id, "8")).andExpect(status().isNotFound());
        http.perform(chunk(id, first.length, new byte[3])).andExpect(status().isConflict());
        http.perform(chunk(id, 0, new byte[3])).andExpect(status().isBadRequest());
        http.perform(chunk(id, 0, new byte[first.length + 1])).andExpect(status().isPayloadTooLarge());
        http.perform(chunk(id, 0, first)).andExpect(status().isOk());
        http.perform(chunk(id, 0, first)).andExpect(jsonPath("$.data.received").value(first.length));
        http.perform(api(HttpMethod.GET, "/" + id, "7"))
                .andExpect(jsonPath("$.data.hashes[0]").value(MediaHashes.digest(first)));
        first[0] = 1;
        http.perform(chunk(id, 0, first)).andExpect(status().isConflict());
        http.perform(api(HttpMethod.PUT, "/" + id + "/chunk", "7").param("offset","4194304")
                .content(new byte[3])).andExpect(status().isUnprocessableEntity());
        http.perform(chunk(id, first.length, new byte[3])).andExpect(jsonPath("$.data.status").value("queued"));
        await().atMost(Duration.ofSeconds(25)).until(() -> "failed".equals(mapper.find(7, id, false).status));
        http.perform(api(HttpMethod.POST, "/" + id + "/play", "7")).andExpect(status().isConflict());
        http.perform(api(HttpMethod.DELETE, "/" + id, "7")).andExpect(status().isOk());
    }

    @Test
    void adminOnlyAndExpiredLeaseRecovery(@Autowired AmqpAdmin broker) throws Exception {
        http.perform(api(HttpMethod.GET, "/admin/tasks", "7")).andExpect(status().isForbidden());
        String id = begin(1);
        sql.update("UPDATE media_item SET status='processing',attempts=1,job_token='first',lease_until=0 WHERE id=?", id);
        worker.dispatch();
        assertThat(mapper.claim(id, "early")).isZero();
        assertThat(mapper.finish(id, "first", "video", 1, 100)).isZero();
        assertThat(mapper.find(7, id, false).retryAt).isPositive();
        sql.update("UPDATE media_item SET status='processing',attempts=3,job_token='last',lease_until=0 WHERE id=?", id);
        worker.dispatch();
        await().atMost(Duration.ofSeconds(12)).until(() ->
                sql.queryForObject("SELECT status='failed' AND NOT dead_pending FROM media_item WHERE id=?", Boolean.class, id));
        QueueInformation deadQueue = broker.getQueueInfo(QUEUE + ".dead");
        assertThat(deadQueue).as("媒体死信队列").isNotNull();
        assertThat(deadQueue.getMessageCount()).isPositive();
        http.perform(api(HttpMethod.GET, "/admin/tasks", "9").param("status", "failed"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.overview.failed").isNotEmpty())
                .andExpect(jsonPath("$.data.tasks[0].name").doesNotExist());
        String retry = "/admin/tasks/" + id + "/retry";
        http.perform(api(HttpMethod.POST, retry, "7")).andExpect(status().isForbidden());
        http.perform(api(HttpMethod.POST, retry, "9")).andExpect(status().isOk());
        http.perform(api(HttpMethod.POST, retry, "9")).andExpect(status().isConflict());
        sql.update("UPDATE media_item SET status='deleted',cleanup_pending=TRUE WHERE id=?", id);
    }

    @Test
    void quotaAndCleanup() throws Exception {
        String[] ids = new String[4];
        for (int index = 0; index < ids.length; index++) {
            ids[index] = begin(512 * 1024 * 1024);
        }
        http.perform(api(HttpMethod.POST, "", "7").contentType("application/json")
                .content("{\"name\":\"full.mp4\",\"size\":1}")).andExpect(status().isConflict());
        for (String id : ids) {
            http.perform(api(HttpMethod.DELETE, "/" + id, "7")).andExpect(status().isOk());
        }
        worker.cleanup();
    }

    @Test
    void transcodeAndPlayAudioAndVideo() throws Exception {
        for (String kind : List.of("audio", "video")) {
            String source = kind.equals("audio") ? "anullsrc=r=44100:cl=mono" : "color=c=blue:s=1280x720:r=12";
            Path file = root.resolve(kind + ".mp4");
            Process command = new ProcessBuilder("ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi",
                    "-i", source, "-t", "1", file.toString()).redirectError(ProcessBuilder.Redirect.INHERIT).start();
            try {
                assertThat(command.waitFor(20, java.util.concurrent.TimeUnit.SECONDS)).isTrue();
                assertThat(command.exitValue()).isZero();
            } finally {
                command.destroyForcibly();
            }
            byte[] bytes = Files.readAllBytes(file);
            String id = begin(bytes.length);
            http.perform(chunk(id, 0, bytes)).andExpect(status().isOk());
            await().atMost(Duration.ofSeconds(30)).until(() -> mapper.playable(id) != null);
            assertThat(mapper.playable(id).kind).isEqualTo(kind);
            String product = id + "/" + mapper.playable(id).jobToken + "/" + file.getFileName();
            if (kind.equals("audio")) {
                product = id + "/" + mapper.playable(id).jobToken + "/audio.m4a";
            }
            assertThat(storage.size(product)).isPositive();
            assertThat(mapper.claim(id, "duplicate")).isZero();
            String stream = "/" + id + "/content/stream";
            http.perform(api(HttpMethod.GET, stream, null)).andExpect(status().isForbidden());
            http.perform(api(HttpMethod.POST, "/" + id + "/play", "8")).andExpect(status().isNotFound());
            String header = http.perform(api(HttpMethod.POST, "/" + id + "/play", "7")).andExpect(status().isOk())
                    .andReturn().getResponse().getHeader("Set-Cookie");
            assertThat(header).contains("HttpOnly", "SameSite=Strict", "Path=/api/media/" + id + "/content");
            Cookie ticket = new Cookie("ej_media", header.split(";", 2)[0].substring("ej_media=".length()));
            http.perform(api(HttpMethod.GET, stream, null).cookie(ticket).header("Range", "bytes=2-12"))
                    .andExpect(status().isPartialContent()).andExpect(header().longValue("Content-Length", 11))
                    .andExpect(result -> assertThat(result.getResponse().getContentAsByteArray()).hasSize(11));
            if ("video".equals(kind)) {
                verifyPublication(id);
                String prefix = "/" + id + "/content/";
                http.perform(api(HttpMethod.GET, prefix + "master.m3u8", null)).andExpect(status().isForbidden());
                String master = http.perform(api(HttpMethod.GET, prefix + "master.m3u8", null).cookie(ticket))
                        .andExpect(status().isOk()).andReturn().getResponse().getContentAsString();
                assertThat(master).contains("640x360", "1280x720", "v0.m3u8", "v1.m3u8").doesNotContain("1080");
                for (String level : List.of("v0", "v1")) {
                    String index = http.perform(api(HttpMethod.GET, prefix + level + ".m3u8", null).cookie(ticket))
                            .andExpect(status().isOk()).andReturn().getResponse().getContentAsString();
                    assertThat(index).contains("#EXT-X-BYTERANGE", level + ".ts");
                    http.perform(api(HttpMethod.GET, prefix + level + ".ts", null).cookie(ticket)
                            .header("Range","bytes=0-187")).andExpect(status().isPartialContent())
                            .andExpect(header().longValue("Content-Length", 188));
                }
            }
            http.perform(api(HttpMethod.HEAD, stream, null).cookie(ticket)).andExpect(status().isOk())
                    .andExpect(content().bytes(new byte[0]));
            http.perform(api(HttpMethod.GET, stream, null).cookie(ticket).header("Range", "bytes=999999999-"))
                    .andExpect(status().isRequestedRangeNotSatisfiable());
            http.perform(api(HttpMethod.GET, "/" + id + "/content/cover", null).cookie(ticket))
                    .andExpect(status().is(kind.equals("video") ? 200 : 403));
            http.perform(api(HttpMethod.DELETE, "/" + id, "7")).andExpect(status().isOk());
            http.perform(api(HttpMethod.GET, stream, null).cookie(ticket)).andExpect(status().isForbidden());
            worker.cleanup();
            String removed = product;
            org.assertj.core.api.Assertions.assertThatThrownBy(() -> storage.size(removed)).isInstanceOf(java.io.IOException.class);
        }
    }
    private final HttpClient client = HttpClient.newHttpClient();

    private HttpResponse<byte[]> send(String method, String path, byte[] data, String cookie) throws Exception {
        IdentityTokens.Principal actor = cookie == null ? new IdentityTokens.Principal("55", "a".repeat(64), 1, List.of())
                : IdentityTokens.Principal.guest();
        String token = IdentityTokens.issue(signer, "fixture", "easyjob-gateway", "easyjob-media",
                IdentityTokens.INTERNAL, actor, 15, method, BASE + path.split("[?]")[0], "load");
        HttpRequest.Builder request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + BASE + path))
                .timeout(Duration.ofSeconds(30)).header(IdentityTokens.HEADER, token);
        if (data != null) {
            request.header("Content-Type", method.equals("PUT") ? "application/octet-stream" : "application/json")
                    .header("X-Chunk-SHA256", MediaHashes.digest(data));
        }
        if (cookie != null) {
            request.header("Cookie", cookie).header("Range", "bytes=0-1023");
        }
        HttpResponse<byte[]> response = client.send(request.method(method, data == null ?
                HttpRequest.BodyPublishers.noBody() : HttpRequest.BodyPublishers.ofByteArray(data)).build(),
                HttpResponse.BodyHandlers.ofByteArray());
        assertThat(response.statusCode()).isEqualTo(cookie == null ? 200 : 206);
        return response;
    }

    @Test
    @EnabledIfEnvironmentVariable(named="MEDIA_LOAD_TEST", matches="true")
    void concurrentHttpUploadTranscodeAndPlayback() throws Exception {
        Path file = root.resolve("load.mp4");
        Process generator = new ProcessBuilder("ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi",
                "-i", "testsrc2=size=1280x720:rate=24", "-t", "6", "-threads", "2", "-c:v", "libx264",
                "-preset", "ultrafast", file.toString()).start();
        assertThat(generator.waitFor(35, java.util.concurrent.TimeUnit.SECONDS)).isTrue();
        assertThat(generator.exitValue()).isZero();
        byte[] content = Files.readAllBytes(file);
        int users = 8;
        int reads = 96;
        try (ExecutorService pool = Executors.newFixedThreadPool(16)) {
            long start = System.nanoTime();
            List<CompletableFuture<String>> uploads = IntStream.range(0, users).mapToObj(index ->
                    CompletableFuture.supplyAsync(() -> {
                        try {
                            byte[] body = json.writeValueAsBytes(Map.of("name", "fixture.mp4", "size", content.length));
                            String id = json.readTree(send("POST", "", body, null).body()).path("data").path("id").asText();
                            for (int offset = 0; offset < content.length; offset += MediaService.CHUNK_BYTES) {
                                send("PUT", "/" + id + "/chunk?offset=" + offset, java.util.Arrays.copyOfRange(content,
                                        offset, Math.min(offset + MediaService.CHUNK_BYTES, content.length)), null);
                            }
                            return id;
                        } catch (Exception failure) {
                            throw new IllegalStateException(failure);
                        }
                    }, pool)).toList();
            List<String> ids = uploads.stream().map(CompletableFuture::join).toList();
            long uploaded = System.nanoTime();
            await().atMost(Duration.ofSeconds(180)).until(() -> ids.stream().allMatch(id -> mapper.playable(id) != null));
            long ready = System.nanoTime();
            Map<String, String> cookies = new java.util.HashMap<>();
            for (String id : ids) {
                cookies.put(id, send("POST", "/" + id + "/play", null, null).headers()
                        .firstValue("Set-Cookie").orElseThrow().split(";")[0]);
            }
            long play = System.nanoTime();
            List<CompletableFuture<Long>> requests = IntStream.range(0, reads).mapToObj(i ->
                    CompletableFuture.supplyAsync(() -> {
                        String id = ids.get(i % ids.size());
                        long before = System.nanoTime();
                        try {
                            assertThat(send("GET", "/" + id + "/content/v0.ts", null, cookies.get(id)).body()).hasSize(1024);
                            return (System.nanoTime() - before) / 1000000;
                        } catch (Exception failure) {
                            throw new IllegalStateException(failure);
                        }
                    }, pool)).toList();
            List<Long> times = requests.stream().map(CompletableFuture::join).sorted().toList();
            System.out.printf("MEDIA_LOAD files=%d bytesEach=%d uploadMs=%d readyMs=%d reads=%d concurrency=16 readMs=%d p95Ms=%d%n",
                    users, content.length, (uploaded-start)/1000000, (ready-start)/1000000,
                    reads, (System.nanoTime()-play)/1000000, times.get((int) Math.ceil(reads*0.95)-1));
            for (String id : ids) {
                send("DELETE", "/" + id, null, null);
            }
            worker.cleanup();
        }
    }
}
