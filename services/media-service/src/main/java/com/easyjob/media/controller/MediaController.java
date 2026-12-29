package com.easyjob.media.controller;

import com.easyjob.media.model.MediaItem;
import com.easyjob.media.model.VideoSubmission;
import com.easyjob.media.service.VideoSubmissions;
import com.easyjob.media.service.MediaService;
import com.easyjob.media.service.MediaService.Playback;
import com.fasterxml.jackson.databind.JsonNode;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.io.InputStream;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpRange;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseCookie;
import org.springframework.http.ResponseEntity;
import org.springframework.util.StreamUtils;
import org.springframework.web.bind.annotation.CookieValue;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestAttribute;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api/media")
public class MediaController {
    private final MediaService service;
    private final VideoSubmissions submissions;
    private final boolean secure;

    public MediaController(MediaService service, VideoSubmissions submissions, @Value("${media.secure-cookie}") boolean secure) {
        this.service = service;
        this.submissions = submissions;
        this.secure = secure;
    }

    public record Result<T>(int code, T data) {
        static <T> Result<T> ok(T data) {
            return new Result<>(200, data);
        }
    }

    private static final String SUBMISSION = "/submissions/{id:[0-9a-f]{32}}";

    @GetMapping(SUBMISSION)
    public Result<VideoSubmission> submission(@RequestAttribute long mediaOwner, @PathVariable String id) {
        return Result.ok(submissions.detail(mediaOwner, id));
    }

    @PutMapping(SUBMISSION)
    public Result<VideoSubmission> save(@RequestAttribute long mediaOwner, @PathVariable String id,
            @RequestParam long editVersion, @RequestBody VideoSubmission.Fields fields) {
        return Result.ok(submissions.save(mediaOwner, id, editVersion, fields));
    }

    @PostMapping(SUBMISSION + "/submit")
    public Result<VideoSubmission> submit(@RequestAttribute long mediaOwner, @PathVariable String id,
            @RequestParam long editVersion) {
        return Result.ok(submissions.submit(mediaOwner, id, editVersion));
    }

    @PostMapping(SUBMISSION + "/withdraw")
    public Result<VideoSubmission> withdraw(@RequestAttribute long mediaOwner, @PathVariable String id,
            @RequestParam long editVersion) {
        return Result.ok(submissions.withdraw(mediaOwner, id, editVersion));
    }

    @DeleteMapping(SUBMISSION)
    public Result<VideoSubmission> discard(@RequestAttribute long mediaOwner, @PathVariable String id,
            @RequestParam long editVersion) {
        return Result.ok(submissions.discard(mediaOwner, id, editVersion));
    }

    @GetMapping("/videos")
    public Result<MediaService.VideoPage> videos(@RequestParam(defaultValue = "") String q,
            @RequestParam(defaultValue = "") String topic, @RequestParam(defaultValue = "") String sort,
            @RequestParam(defaultValue = "1") int page, @RequestParam(required = false) Long authorId,
            @RequestParam(required = false) String relatedTo) {
        return Result.ok(service.videos(q, topic, sort, page, authorId, relatedTo));
    }

    @GetMapping("/videos/{id:[0-9a-f]{32}}")
    public Result<com.easyjob.media.model.ChannelVideo> video(@PathVariable String id) {
        return Result.ok(service.video(id));
    }

    @PostMapping("/videos/{id:[0-9a-f]{32}}/view")
    public Result<Boolean> viewVideo(@PathVariable String id,
            @RequestAttribute(name="mediaOwner", required=false) Long viewer) {
        service.viewVideo(id, viewer);
        return Result.ok(true);
    }

    @PutMapping("/{id:[0-9a-f]{32}}/publication")
    public Result<Boolean> publish(@RequestAttribute long mediaOwner, @PathVariable String id,
            @RequestBody MediaService.Publication data) {
        service.publish(mediaOwner, id, data);
        return Result.ok(true);
    }

    @DeleteMapping("/{id:[0-9a-f]{32}}/publication")
    public Result<Boolean> unpublish(@RequestAttribute long mediaOwner, @PathVariable String id) {
        service.unpublish(mediaOwner, id);
        return Result.ok(true);
    }

    @PutMapping("/{id:[0-9a-f]{32}}/cover")
    public Result<VideoSubmission> updateCover(@RequestAttribute long mediaOwner, @PathVariable String id,
            @RequestParam long editVersion, HttpServletRequest request) throws IOException {
        if (request.getContentLengthLong() > MediaService.COVER_MAX_BYTES) {
            throw new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE, "封面图片不能超过 5 MiB");
        }
        byte[] bytes = request.getInputStream().readNBytes(MediaService.COVER_MAX_BYTES + 1);
        if (bytes.length == 0) {
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "请上传有效的封面图片");
        }
        if (bytes.length > MediaService.COVER_MAX_BYTES) {
            throw new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE, "封面图片不能超过 5 MiB");
        }
        return Result.ok(service.updateCover(mediaOwner, id, bytes, editVersion));
    }

    @GetMapping("/admin/reviews/{id:[0-9a-f]{32}}")
    public Result<com.easyjob.media.model.VideoReview> reviewDetail(@RequestAttribute boolean mediaAdmin,
            @PathVariable String id) {
        requireAdmin(mediaAdmin);
        return Result.ok(service.reviewDetail(id));
    }

    @GetMapping("/admin/reviews")
    public Result<MediaService.ReviewPage> reviews(@RequestAttribute boolean mediaAdmin,
            @RequestParam(defaultValue = "pending") String status, @RequestParam(defaultValue = "1") int page) {
        requireAdmin(mediaAdmin);
        return Result.ok(service.reviews(status, page));
    }

    @PostMapping("/admin/reviews/{id:[0-9a-f]{32}}/play")
    public Result<Map<String, Integer>> reviewPlay(@RequestAttribute boolean mediaAdmin, @PathVariable String id,
            @RequestParam long version, HttpServletResponse response) {
        requireAdmin(mediaAdmin);
        return ticket(response, id, service.reviewTicket(id, version));
    }

    @PostMapping("/admin/reviews/{id:[0-9a-f]{32}}")
    public Result<Boolean> review(@RequestAttribute boolean mediaAdmin, @RequestAttribute long mediaOwner,
            @PathVariable String id, @RequestBody MediaService.Decision decision) {
        requireAdmin(mediaAdmin);
        service.decide(mediaOwner, id, decision);
        return Result.ok(true);
    }

    @GetMapping("/admin/tasks")
    public Result<MediaService.Dashboard> dashboard(@RequestAttribute boolean mediaAdmin,
            @RequestParam(defaultValue = "") String status, @RequestParam(defaultValue = "1") int page) {
        requireAdmin(mediaAdmin);
        return Result.ok(service.dashboard(status, page));
    }

    @PostMapping("/admin/tasks/{id}/retry")
    public Result<Boolean> retry(@RequestAttribute boolean mediaAdmin, @PathVariable String id) {
        requireAdmin(mediaAdmin);
        service.retry(id);
        return Result.ok(true);
    }

    private void requireAdmin(boolean admin) {
        if (!admin) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "需要管理员权限");
        }
    }

    @GetMapping
    public Result<List<MediaItem>> list(@RequestAttribute long mediaOwner) {
        return Result.ok(service.list(mediaOwner));
    }

    @PostMapping
    public Result<MediaItem> create(@RequestAttribute long mediaOwner, @RequestBody JsonNode body) {
        JsonNode size = body.path("size");
        if (body.size() != 2 || !body.path("name").isTextual() || !size.isIntegralNumber() || !size.canConvertToLong()) {
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "请提供文件名和文件大小");
        }
        return Result.ok(service.create(mediaOwner, body.get("name").textValue(), size.longValue()));
    }

    @GetMapping("/{id}")
    public Result<MediaItem> detail(@RequestAttribute long mediaOwner, @PathVariable String id) {
        return Result.ok(service.detail(mediaOwner, id));
    }

    @PutMapping("/{id}/chunk")
    public Result<MediaItem> append(@RequestAttribute long mediaOwner, @PathVariable String id,
                                    @RequestParam long offset, @RequestHeader(value="X-Chunk-SHA256", defaultValue="") String hash,
                                    HttpServletRequest request) throws IOException {
        if (request.getContentLengthLong() > MediaService.CHUNK_BYTES) {
            throw new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE, "分片不能超过 4 MiB");
        }
        byte[] bytes = request.getInputStream().readNBytes(MediaService.CHUNK_BYTES + 1);
        if (bytes.length > MediaService.CHUNK_BYTES) {
            throw new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE, "分片不能超过 4 MiB");
        }
        return Result.ok(service.append(mediaOwner, id, offset, bytes, hash));
    }

    @DeleteMapping("/{id}")
    public Result<Boolean> delete(@RequestAttribute long mediaOwner, @PathVariable String id) {
        service.delete(mediaOwner, id);
        return Result.ok(true);
    }

    @PostMapping("/{id}/play")
    public Result<Map<String, Integer>> authorize(@RequestAttribute long mediaOwner, @PathVariable String id,
                                                   HttpServletResponse response) {
        return ticket(response, id, service.authorize(mediaOwner, id));
    }

    private Result<Map<String, Integer>> ticket(HttpServletResponse response, String id, String token) {
        ResponseCookie cookie = ResponseCookie.from("ej_media", token).path("/api/media/" + id + "/content")
                .httpOnly(true).secure(secure).sameSite("Strict").maxAge(MediaService.TICKET_SECONDS).build();
        response.setHeader(HttpHeaders.SET_COOKIE, cookie.toString());
        response.setHeader(HttpHeaders.CACHE_CONTROL, "no-store");
        return Result.ok(Map.of("expiresIn", MediaService.TICKET_SECONDS));
    }

    @GetMapping("/{id}/content/{part:stream|cover|master[.]m3u8|v[0-2][.](?:m3u8|ts)}")
    public void play(@PathVariable String id, @PathVariable String part,
                     @CookieValue(value="ej_media", required=false) String token,
                     @RequestHeader(value="Range", required=false) String range,
                     HttpServletRequest request, HttpServletResponse response) throws IOException {
        Playback file = service.playback(id, token, part);
        long start = 0;
        long end = file.size() - 1;
        response.setHeader(HttpHeaders.CACHE_CONTROL, "private, no-store");
        response.setHeader(HttpHeaders.ACCEPT_RANGES, "bytes");
        response.setHeader("X-Content-Type-Options", "nosniff");
        response.setHeader("Cross-Origin-Resource-Policy", "same-origin");
        if (range != null) {
            try {
                List<HttpRange> ranges = HttpRange.parseRanges(range);
                if (ranges.size() != 1) {
                    throw new IllegalArgumentException("Only a single range is supported");
                }
                start = ranges.getFirst().getRangeStart(file.size());
                end = ranges.getFirst().getRangeEnd(file.size());
                if (start > end || start < 0) {
                    throw new IllegalArgumentException("Invalid range");
                }
            } catch (IllegalArgumentException invalid) {
                response.setStatus(416);
                response.setHeader(HttpHeaders.CONTENT_RANGE, "bytes */" + file.size());
                return;
            }
            response.setStatus(206);
            response.setHeader(HttpHeaders.CONTENT_RANGE, "bytes " + start + "-" + end + "/" + file.size());
        }
        long length = end - start + 1;
        response.setContentType(file.mime());
        response.setContentLengthLong(length);
        if (!"HEAD".equals(request.getMethod())) {
            try (InputStream stream = service.open(file, start, length)) {
                StreamUtils.copyRange(stream, response.getOutputStream(), 0, length - 1);
            }
        }
    }

    @ExceptionHandler(ResponseStatusException.class)
    public ResponseEntity<Map<String, Object>> error(ResponseStatusException failure) {
        int status = failure.getStatusCode().value();
        String message = Objects.requireNonNullElse(failure.getReason(), "媒体请求失败");
        return ResponseEntity.status(status).body(Map.of("code", status, "message", message));
    }
}
