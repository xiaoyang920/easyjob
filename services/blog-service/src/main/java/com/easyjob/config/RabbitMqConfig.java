package com.easyjob.config;

import org.springframework.amqp.core.*;
import org.springframework.amqp.rabbit.connection.CachingConnectionFactory;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.amqp.rabbit.retry.MessageRecoverer;
import org.springframework.amqp.rabbit.retry.RepublishMessageRecovererWithConfirms;
import org.springframework.amqp.support.converter.Jackson2JsonMessageConverter;
import org.springframework.amqp.support.converter.MessageConverter;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import static com.easyjob.constants.RabbitMqConstants.*;

@Configuration
public class RabbitMqConfig {
    private static final String DEAD_NOTIFICATIONS = "notification.push.dead";
    /**
     * 创建消息转换器
     */
    @Bean
    public MessageConverter jsonMessageConverter(){
        return new Jackson2JsonMessageConverter();
    }
    @Bean
    public Queue notificationQueue(){
        return  new Queue(QUEUE_NOTIFICATION, true);
    }
    @Bean
    public Binding notificationBinding(@Qualifier("notificationQueue") Queue notificationQueue, TopicExchange topicExchange){
        return BindingBuilder.bind(notificationQueue).to(topicExchange)
                .with(ROUTING_KEY_NOTIFICATION);
    }

    @Bean
    public Queue deadNotificationQueue() {
        return QueueBuilder.durable(DEAD_NOTIFICATIONS).build();
    }

    @Bean
    public MessageRecoverer notificationMessageRecoverer(RabbitTemplate template) {
        // Keep the existing queue declaration compatible with brokers that already have it.
        return new RepublishMessageRecovererWithConfirms(template, "", DEAD_NOTIFICATIONS,
                CachingConnectionFactory.ConfirmType.CORRELATED);
    }
}
