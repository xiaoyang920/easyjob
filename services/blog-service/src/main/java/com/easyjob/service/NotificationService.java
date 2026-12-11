package com.easyjob.service;

import com.baomidou.mybatisplus.core.metadata.IPage;
import com.baomidou.mybatisplus.extension.service.IService;
import com.easyjob.dto.NotificationMessage;
import com.easyjob.entity.Notification;

import java.util.List;

public interface NotificationService extends IService<Notification> {
    void send(NotificationMessage message);

    List<Notification> getUnread(Long userId);

    IPage<Notification> getAll(Long userId, Integer page, Integer size, Integer type, boolean unreadOnly);

    void markAsRead(Long notificationId, Long userId);

    void markAllAsRead(Long userId);

    Integer getUnreadCount(Long userId);
}
