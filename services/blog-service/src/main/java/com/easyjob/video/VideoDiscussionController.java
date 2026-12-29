package com.easyjob.video;

import com.easyjob.exception.BusinessException;
import com.easyjob.utils.UserContext;
import com.easyjob.vo.ResponseVO;
import lombok.RequiredArgsConstructor;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

@RestController
@RequiredArgsConstructor
@RequestMapping("/api")
public class VideoDiscussionController {
    private static final String VIDEO = "/videos/{video:[0-9a-f]{32}}";
    private final VideoDiscussion service;

    public record Comment(String text, Long replyTo) {}
    public record Bullet(String text, Integer atMs, String color) {}
    public record Report(String reason) {}

    private long user() {
        Long id = UserContext.getUserId();
        if (id == null) throw new BusinessException(401, "请先登录");
        return id;
    }

    @GetMapping(VIDEO + "/comments")
    public ResponseVO<?> comments(@PathVariable String video, @RequestParam(defaultValue="latest") String sort,
                                  @RequestParam(defaultValue="1") int page, @RequestParam(defaultValue="20") int size) {
        return ResponseVO.success(service.comments(video, UserContext.getUserId(), 0, sort, page, size));
    }

    @GetMapping(VIDEO + "/comments/{id}")
    public ResponseVO<?> detail(@PathVariable String video, @PathVariable long id) {
        return ResponseVO.success(service.detail(video, UserContext.getUserId(), id));
    }

    @GetMapping(VIDEO + "/comments/{root}/replies")
    public ResponseVO<?> replies(@PathVariable String video, @PathVariable long root,
                                 @RequestParam(defaultValue="1") int page, @RequestParam(defaultValue="20") int size) {
        if (root <= 0) throw new BusinessException(400, "评论编号无效");
        return ResponseVO.success(service.comments(video, UserContext.getUserId(), root, "latest", page, size));
    }

    @PostMapping(VIDEO + "/comments")
    public ResponseVO<?> comment(@PathVariable String video, @RequestBody Comment body) {
        return ResponseVO.success(service.comment(video, user(), body.text(), body.replyTo()));
    }

    @GetMapping(VIDEO + "/danmaku")
    public ResponseVO<?> bullets(@PathVariable String video, @RequestParam int fromMs, @RequestParam int toMs,
                                 @RequestParam(defaultValue="0") long afterId) {
        return ResponseVO.success(service.bullets(video, fromMs, toMs, afterId));
    }

    @PostMapping(VIDEO + "/danmaku")
    public ResponseVO<?> bullet(@PathVariable String video, @RequestBody Bullet body) {
        return ResponseVO.success(service.bullet(video, user(), body.text(), body.atMs(), body.color()));
    }

    @RequestMapping(value=VIDEO + "/comments/{id}/like", method={RequestMethod.PUT, RequestMethod.DELETE})
    public ResponseVO<?> like(@PathVariable String video, @PathVariable long id, jakarta.servlet.http.HttpServletRequest request) {
        return ResponseVO.success(service.like(video, user(), id, "PUT".equals(request.getMethod())));
    }

    @RequestMapping(value=VIDEO + "/comments/{id}/pin", method={RequestMethod.PUT, RequestMethod.DELETE})
    public ResponseVO<?> pin(@PathVariable String video, @PathVariable long id, jakarta.servlet.http.HttpServletRequest request) {
        service.pin(video, user(), id, "PUT".equals(request.getMethod()));
        return ResponseVO.success(true);
    }

    @DeleteMapping(VIDEO + "/{kind:comments|danmaku}/{id}")
    public ResponseVO<?> remove(@PathVariable String video, @PathVariable String kind, @PathVariable long id) {
        service.remove(video, kind, user(), id);
        return ResponseVO.success(true);
    }

    @PostMapping(VIDEO + "/{kind:comments|danmaku}/{id}/reports")
    public ResponseVO<?> report(@PathVariable String video, @PathVariable String kind, @PathVariable long id,
                                @RequestBody Report body) {
        service.report(video, kind, user(), id, body.reason());
        return ResponseVO.success(true);
    }

    @GetMapping("/admin/video-reports")
    public ResponseVO<?> reports(@RequestParam(defaultValue="1") int page, @RequestParam(defaultValue="20") int size) {
        return ResponseVO.success(service.reports(user(), page, size));
    }

    @PostMapping("/admin/video-reports/{id}/{action:remove|dismiss}")
    public ResponseVO<?> resolve(@PathVariable long id, @PathVariable String action) {
        service.resolve(user(), id, action);
        return ResponseVO.success(true);
    }

    @ExceptionHandler({org.springframework.web.bind.MissingServletRequestParameterException.class,
            org.springframework.web.method.annotation.MethodArgumentTypeMismatchException.class,
            org.springframework.http.converter.HttpMessageNotReadableException.class})
    ResponseEntity<?> malformed() {
        return ResponseEntity.badRequest().body(ResponseVO.error(400, "互动参数无效"));
    }

    @ExceptionHandler(BusinessException.class)
    ResponseEntity<?> error(BusinessException e) {
        return ResponseEntity.status(e.getCode()).body(ResponseVO.error(e.getCode(), e.getMessage()));
    }
}
