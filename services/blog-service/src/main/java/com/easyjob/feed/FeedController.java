package com.easyjob.feed;

import com.easyjob.utils.UserContext;
import com.easyjob.vo.ResponseVO;
import jakarta.servlet.http.HttpServletResponse;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/recommendation")
@RequiredArgsConstructor
public class FeedController {
    private final HomeFeed feed;
    private final VideoFeedback feedback;
    private static final String VIDEO = "/feedback/videos/{id:[0-9a-f]{32}}";
    public record Choice(String kind) {}

    @GetMapping("/feed")
    public ResponseVO<?> feed(@RequestParam(defaultValue="all") String type,
                              @RequestParam(defaultValue="1") int page,
                              @RequestParam(defaultValue="12") int size, HttpServletResponse response) {
        response.setHeader("Cache-Control","private, no-store");
        return ResponseVO.success(feed.page(UserContext.getUserId(),type,page,size));
    }

    @GetMapping("/feedback/videos")
    public ResponseVO<?> list() { return ResponseVO.success(feedback.list(UserContext.getUserId())); }

    @PutMapping(VIDEO)
    public ResponseVO<?> save(@PathVariable String id, @RequestBody Choice choice) {
        feedback.save(UserContext.getUserId(),id,choice.kind());
        return ResponseVO.success("已更新推荐偏好");
    }

    @DeleteMapping(VIDEO)
    public ResponseVO<?> remove(@PathVariable String id) {
        feedback.remove(UserContext.getUserId(),id);
        return ResponseVO.success("已恢复推荐");
    }
}
