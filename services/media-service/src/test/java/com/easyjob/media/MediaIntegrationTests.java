package com.easyjob.media;

import com.easyjob.media.mapper.MediaMapper;
import com.easyjob.media.model.MediaHashes;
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
        "spring.sql.init.schema-locations=file:../python-agent/migrations/074_media.sql,file:../python-agent/migrations/075_media_pipeline.sql",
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
    }

    private MockHttpServletRequestBuilder api(HttpMethod method, String path, String owner) {
        IdentityTokens.Principal principal = owner == null ? IdentityTokens.Principal.guest()
                : new IdentityTokens.Principal(owner, "a".repeat(64), 1, "9".equals(owner) ? List.of("2") : List.of());
        String token = IdentityTokens.issue(signer, "fixture", "easyjob-gateway", "easyjob-media",
                IdentityTokens.INTERNAL, principal, 15, method.name(), BASE + path, "test");
        return MockMvcRequestBuilders.request(method, BASE + path).header(IdentityTokens.HEADER, token);
    }

    private String begin(int size) throws Exception {
        String response = http.perform(api(HttpMethod.POST, "", "7").contentType("application/json")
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
