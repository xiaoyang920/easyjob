package com.easyjob.media.controller;

import com.easyjob.media.controller.MediaController.Result;
import com.easyjob.media.mapper.AnalysisMapper;
import com.easyjob.media.service.VideoAnalyzer;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.io.IOException;
import java.util.List;
import java.util.UUID;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api/media")
public class VideoAnalysisController {
    private static final String ID = "/{id:[0-9a-f]{32}}";
    private static final DefaultRedisScript<Long> COUNT = new DefaultRedisScript<>(
            "local n=redis.call('incr',KEYS[1]); if n==1 then redis.call('expire',KEYS[1],120) end; return n", Long.class);
    private final AnalysisMapper mapper;
    private final ObjectMapper json;
    private final VideoAnalyzer analyzer;
    private final StringRedisTemplate redis;

    public VideoAnalysisController(AnalysisMapper mapper, ObjectMapper json, VideoAnalyzer analyzer, StringRedisTemplate redis) {
        this.mapper = mapper;
        this.json = json;
        this.analyzer = analyzer;
        this.redis = redis;
    }

    private AnalysisMapper.Analysis read(String id, Long user) {
        var row = mapper.read(id, user);
        if (row == null) throw new ResponseStatusException(HttpStatus.NOT_FOUND, "视频不可用");
        return row;
    }

    private Result<ObjectNode> detail(AnalysisMapper.Analysis row) throws IOException {
        ObjectNode view = row.result() == null ? json.createObjectNode() : (ObjectNode) json.readTree(row.result());
        view.remove("_vectors");
        view.put("status", row.result() == null && !analyzer.enabled() ? "disabled" : row.status());
        view.put("duration", row.duration());
        return Result.ok(view);
    }

    @GetMapping("/videos" + ID + "/analysis")
    public Result<ObjectNode> published(@PathVariable String id) throws IOException {
        return detail(read(id, null));
    }

    @GetMapping(ID + "/analysis")
    public Result<ObjectNode> analysis(@PathVariable String id, @RequestAttribute long mediaOwner) throws IOException {
        return detail(read(id, mediaOwner));
    }

    @PostMapping(ID + "/analysis/retry")
    public Result<Boolean> retry(@PathVariable String id, @RequestAttribute long mediaOwner) {
        if (!analyzer.enabled()) throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE);
        if (mapper.retry(id, mediaOwner) != 1) throw new ResponseStatusException(HttpStatus.CONFLICT, "只能重试自己的失败任务");
        return Result.ok(true);
    }

    public record Question(String question, Double atSec) {}

    @PostMapping(ID + "/ask")
    public Result<ObjectNode> ask(@PathVariable String id, @RequestAttribute long mediaOwner, @RequestBody Question body) {
        return respond(id, mediaOwner, body.question(), body.atSec(), false);
    }

    @PostMapping(ID + "/article-preview")
    public Result<ObjectNode> article(@PathVariable String id, @RequestAttribute long mediaOwner) {
        return respond(id, mediaOwner, "将视频整理为文章", null, true);
    }

    private Result<ObjectNode> respond(String id, long user, String question, Double at, boolean article) {
        var row = read(id, user);
        if (article && !row.mine()) throw new ResponseStatusException(HttpStatus.FORBIDDEN, "仅作者可生成文章");
        if (question == null || question.isBlank() || question.length() > 500
                || (at != null && (!Double.isFinite(at) || at < 0 || at > row.duration())))
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请检查问题及播放时间");
        if (!analyzer.enabled()) throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE);
        if (row.result() == null) throw new ResponseStatusException(HttpStatus.CONFLICT, "视频分析尚未完成");
        String key = "easyjob:media:questions:" + user + ":" + System.currentTimeMillis()/60000;
        Long count = redis.execute(COUNT, List.of(key));
        if (count == null || count > 12) throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS);
        try {
            var analysis = (ObjectNode) json.readTree(row.result());
            if (at != null && question.matches("(?is).*(画面|屏幕|图中|截图|黑板|投影|幻灯片|slide|screen).*"))
                analyzer.addFrame(analysis, id, row.source(), at);
            if (article && analysis.path("segments").isEmpty())
                throw new ResponseStatusException(HttpStatus.CONFLICT, "没有可引用的片段");
            var reply = analyzer.respond(analysis, question.strip(), at, article);
            reply.put("frameUsed", analysis.has("_frame"));
            if (mapper.visible(id, user, row.revision()) != 1)
                throw new ResponseStatusException(HttpStatus.CONFLICT, "视频状态已更新");
            if (article) {
                // The existing article endpoint performs the actual write after the author confirms.
                reply.putObject("draft").put("title", row.title() == null ? "视频笔记" : row.title())
                        .put("clientRequestId", UUID.randomUUID().toString()).put("contentType", 2)
                        .put("content", reply.path("answer").asText()).put("status", 0);
            }
            return Result.ok(reply);
        } catch (VideoAnalyzer.Busy busy) {
            throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS);
        } catch (IOException | InterruptedException failure) {
            if (failure instanceof InterruptedException) Thread.currentThread().interrupt();
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "请稍后重试");
        }
    }
}
