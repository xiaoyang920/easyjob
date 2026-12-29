package com.easyjob.media.service;

import com.easyjob.media.storage.MediaStorage;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.io.*;
import java.net.URI;
import java.net.http.*;
import java.time.Duration;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

@Component
public class VideoAnalyzer {
    private final MediaStorage storage;
    private final ObjectMapper json;
    private final String endpoint;
    private final String secret;
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3))
            .version(HttpClient.Version.HTTP_1_1).build();

    public VideoAnalyzer(MediaStorage storage, ObjectMapper json, @Value("${VIDEO_AI_URL:}") String endpoint,
                         @Value("${VIDEO_AI_TOKEN:}") String secret) {
        this.storage = storage;
        this.json = json;
        this.endpoint = endpoint.replaceAll("/+$", "");
        this.secret = secret;
    }

    public boolean enabled() { return !endpoint.isBlank() && !secret.isBlank(); }

    private ObjectNode post(String path, String type, HttpRequest.BodyPublisher body, int timeout)
            throws IOException, InterruptedException {
        if (!enabled()) throw new IOException("Video analysis disabled");
        var request = HttpRequest.newBuilder(URI.create(endpoint + path))
                .header("Authorization", "Bearer " + secret).header("Content-Type", type)
                .timeout(Duration.ofSeconds(timeout)).POST(body).build();
        var response = http.send(request, HttpResponse.BodyHandlers.ofByteArray());
        if (response.statusCode() == 429) throw new Busy();
        if (response.statusCode() != 200 || response.body().length > 2_000_000
                || !(json.readTree(response.body()) instanceof ObjectNode result))
            throw new IOException("Invalid video analysis response");
        return result;
    }

    public static class Busy extends IOException {}

    public String analyze(String id, String token) throws IOException, InterruptedException {
        String key = id + "/" + token + "/video.mp4";
        long bytes = storage.size(key);
        try (var in = storage.open(key, 0, bytes)) {
            var publisher = HttpRequest.BodyPublishers.ofInputStream(() -> in);
            var result = post("/analyze", "video/mp4", HttpRequest.BodyPublishers.fromPublisher(publisher, bytes), 3550);
            var cues = result.path("segments");
            if (!cues.isArray() || cues.size() > 5000 || !result.path("chapters").isArray()
                    || !result.path("summary").isTextual()) throw new IOException("Invalid transcript");
            double previous = 0;
            for (var cue : cues) {
                double start = cue.path("startSec").asDouble(-1);
                double end = cue.path("endSec").asDouble(-1);
                if (!(previous <= start && start <= end && end <= 7201)
                        || !cue.path("text").isTextual() || cue.path("text").asText().isBlank())
                    throw new IOException("Invalid timestamp or empty text");
                previous = start;
            }
            return json.writeValueAsString(result);
        }
    }

    public void addFrame(ObjectNode analysis, String id, String token, double at) throws InterruptedException {
        try {
            var frame = VideoFrame.read(storage, id + "/" + token, at);
            var result = post("/frame?offset=" + (at - frame.start()), "video/mp2t",
                    HttpRequest.BodyPublishers.ofByteArray(frame.fragment()), 9);
            if (!result.path("text").asText("").isBlank()) {
                analysis.putObject("_frame").put("kind", "frame").put("text", result.path("text").asText())
                        .put("startSec", at).put("endSec", at);
            }
        } catch (IOException | NumberFormatException unavailable) {
            // Older uploads may not have HLS. The answer still has time-aligned speech and sampled frames.
        }
    }

    public ObjectNode respond(ObjectNode analysis, String question, Double at, boolean article)
            throws IOException, InterruptedException {
        var payload = json.createObjectNode().put("question", question).put("article", article);
        payload.set("analysis", analysis);
        if (at != null) payload.put("at", at);
        var reply = post("/respond", "application/json", HttpRequest.BodyPublishers.ofByteArray(json.writeValueAsBytes(payload)), 16);
        if (!reply.path("answer").isTextual() || !reply.path("citations").isArray())
            throw new IOException("Invalid answer");
        return reply;
    }
}
