package com.easyjob.listener;

import com.easyjob.config.ChatWebSocketHandler;
import com.easyjob.constants.RabbitMqConstants;
import com.easyjob.dto.NotificationMessage;
import com.easyjob.enums.NotificationTypeEnum;
import org.springframework.amqp.rabbit.annotation.RabbitListener;
import org.springframework.stereotype.Component;

import java.util.Map;
import java.util.Objects;

@Component
public class NotificationListener {
    @RabbitListener(queues = RabbitMqConstants.QUEUE_NOTIFICATION)
    public void handleNotification(NotificationMessage message) {
        Map<String, Object> frame = Map.of("type", "notification_update");
        if (NotificationTypeEnum.COMMENT_REPLY.getCode().equals(message.getType())
                && message.getNotificationId() != null && message.getArticleId() != null && message.getTargetId() != null) {
            frame = Map.of("type", "notification_update", "comment", Map.of(
                    "notificationId", message.getNotificationId().toString(),
                    "articleId", message.getArticleId().toString(),
                    "targetId", message.getTargetId().toString(),
                    "senderNickname", Objects.toString(message.getSenderNickname(), ""),
                    "articleTitle", Objects.toString(message.getArticleTitle(), ""),
                    "targetPreview", Objects.toString(message.getTargetPreview(), ""),
                    "content", Objects.toString(message.getContent(), "")));
        }
        if (message.getVideoId() != null && message.getTargetId() != null && message.getNotificationId() != null) {
            frame = Map.of("type", "notification_update", "video", Map.of(
                    "notificationId", message.getNotificationId().toString(), "videoId", message.getVideoId(),
                    "targetId", message.getTargetId().toString(), "content", message.getContent()));
        }
        ChatWebSocketHandler.sendToUser(message.getUserId(), frame);
    }
}
