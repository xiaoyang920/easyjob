package com.easyjob.controller;

import com.easyjob.service.NotificationService;
import com.easyjob.utils.UserContext;
import com.easyjob.vo.ResponseVO;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/notification")
public class NotificationController {
    private final NotificationService notificationService;

    public NotificationController(NotificationService notificationService) {
        this.notificationService = notificationService;
    }

    /**
     * 获取未读消息列表
     */
    @GetMapping("/unread")
    public ResponseVO<?> getUnread() {
        return ResponseVO.success(notificationService.getUnread(UserContext.getUserId()));
    }

    /**
     * 获取未读数量（铃铛红点）
     */
    @GetMapping("/unread-count")
    public ResponseVO<?> unreadCount() {
        return ResponseVO.success(notificationService.getUnreadCount(UserContext.getUserId()));
    }

    /**
     * 分页获取所有消息
     */
    @GetMapping("/list")
    public ResponseVO<?> list(@RequestParam(defaultValue = "1") Integer page,
                              @RequestParam(defaultValue = "20") Integer size,
                              @RequestParam(required = false) Integer type,
                              @RequestParam(defaultValue = "false") boolean unreadOnly) {
        return ResponseVO.success(notificationService.getAll(UserContext.getUserId(), page, size, type, unreadOnly));
    }

    /**
     * 标记单条已读
     */
    @PostMapping("/{notificationId}/read")
    public ResponseVO<?> markRead(@PathVariable Long notificationId) {
        notificationService.markAsRead(notificationId, UserContext.getUserId());
        return ResponseVO.success("已读");
    }

    /**
     * 全部标记已读
     */
    @PostMapping("/read-all")
    public ResponseVO<?> markAllRead() {
        notificationService.markAllAsRead(UserContext.getUserId());
        return ResponseVO.success("全部已读");
    }
}
