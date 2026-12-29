package com.easyjob.video;

import com.easyjob.dto.NotificationMessage;
import com.easyjob.exception.BusinessException;
import com.easyjob.security.RoutePolicy;
import com.easyjob.service.ArticleAccessService;
import com.easyjob.service.NotificationService;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.core.io.FileSystemResource;
import org.springframework.data.redis.connection.lettuce.LettuceConnectionFactory;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.listener.RedisMessageListenerContainer;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.jdbc.datasource.init.ResourceDatabasePopulator;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.socket.*;

import java.net.URI;
import java.util.*;
import java.util.concurrent.*;
import java.util.function.Supplier;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class VideoDiscussionTests {
    static final String V = "a".repeat(32), W = "b".repeat(32);

    @Test void publicAccessIsLimitedToReads() {
        for (String url : List.of("/api/videos/"+V+"/comments","/api/videos/"+V+"/comments/2/replies",
                "/api/videos/"+V+"/danmaku","/ws/video/"+V)) {
            assertEquals(RoutePolicy.Access.OPTIONAL, RoutePolicy.access("GET",url));
            for (String method : List.of("POST","DELETE","PUT"))
                assertEquals(RoutePolicy.Access.REQUIRED, RoutePolicy.access(method,url));
        }
        assertEquals(RoutePolicy.Access.REQUIRED, RoutePolicy.access("GET","/api/admin/video-reports"));
        assertEquals(RoutePolicy.Access.REQUIRED, RoutePolicy.access("GET","/api/videos/"+V+"/comments/2/like"));
    }

    @Test void validationCountsCharactersAndRejectsControlText() {
        assertEquals("🌙",VideoDiscussion.text(" 🌙 ",1));
        for (String s : List.of(" ", "abc", "a\u0000"))
            assertThrows(BusinessException.class, () -> VideoDiscussion.text(s,2));
        var v = new VideoDiscussion(null,null,null,null);
        assertThrows(BusinessException.class, () -> v.bullets(V,0,120001,0));
        assertThrows(BusinessException.class, () -> v.bullet(V,7,"demo",0,"red"));
        assertThrows(BusinessException.class, () -> v.comments(V,null,0,"other",1,20));
    }

    TransactionTemplate tx;
    private <T> T run(Supplier<T> command) { return tx.execute(status -> command.get()); }
    private void write(Runnable command) { tx.executeWithoutResult(status -> command.run()); }
    private void fails(int code, Runnable command) {
        assertEquals(code,assertThrows(BusinessException.class, () -> write(command)).getCode());
    }

    private WebSocketSession client(VideoEvents node,BlockingQueue<String> received) throws Exception {
        WebSocketSession s = mock(WebSocketSession.class);
        when(s.getId()).thenReturn(UUID.randomUUID().toString());
        when(s.getAttributes()).thenReturn(new ConcurrentHashMap<>());
        when(s.getUri()).thenReturn(URI.create("ws://localhost/ws/video/"+V));
        when(s.isOpen()).thenReturn(true);
        doAnswer(call -> { received.add(((TextMessage)call.getArgument(0)).getPayload()); return null; })
                .when(s).sendMessage(any(TextMessage.class));
        node.afterConnectionEstablished(s);
        assertTrue(received.remove().contains("ready"));
        return s;
    }

    @Test
    @EnabledIfEnvironmentVariable(named="MEDIA_TEST_URL", matches="jdbc:mysql://127[.]0[.]0[.]1:[0-9]+/easyjob_media_test[?].+")
    void disposableMysqlAndRedis() throws Exception {
        var ds = new DriverManagerDataSource(System.getenv("MEDIA_TEST_URL"),System.getenv("MEDIA_TEST_USER"),
                System.getenv("MEDIA_TEST_PASSWORD"));
        tx = new TransactionTemplate(new DataSourceTransactionManager(ds));
        var db = new JdbcTemplate(ds);
        db.execute("CREATE TABLE user_info (user_id BIGINT PRIMARY KEY,nick_name VARCHAR(30),avatar VARCHAR(100))");
        db.execute("CREATE TABLE notification (notification_id BIGINT PRIMARY KEY)");
        db.execute("CREATE TABLE media_item(id CHAR(32) PRIMARY KEY,owner_id BIGINT,kind VARCHAR(8),duration DOUBLE,video_title VARCHAR(100),status VARCHAR(16),review_status VARCHAR(16),published_at BIGINT)");
        new ResourceDatabasePopulator(new FileSystemResource("../python-agent/migrations/090_video_interactions.sql")).execute(ds);
        db.update("INSERT INTO user_info VALUES (7,'作者',NULL),(8,'读者',NULL),(9,'管理员',NULL)");
        for (String video : List.of(V,W))
            db.update("INSERT INTO media_item VALUES(?,7,'video',36,'标题','ready','approved',123)",video);
        var access = mock(ArticleAccessService.class);
        when(access.isAdmin(9L)).thenReturn(true);
        var inbox = mock(NotificationService.class);
        List<NotificationMessage> alerts = new ArrayList<>();
        doAnswer(call -> alerts.add(call.getArgument(0))).when(inbox).send(any());
        var redis = new LettuceConnectionFactory("127.0.0.1",6379);
        redis.afterPropertiesSet();
        List<RedisMessageListenerContainer> containers = new ArrayList<>();
        try {
            var client = new StringRedisTemplate(redis);
            var one = new VideoEvents(db,client,new ObjectMapper());
            var two = new VideoEvents(db,client,new ObjectMapper());
            for (var node : List.of(one,two)) {
                var listener = new RedisMessageListenerContainer();
                listener.setConnectionFactory(redis);
                listener.addMessageListener(node,new org.springframework.data.redis.listener.ChannelTopic(VideoEvents.TOPIC));
                listener.afterPropertiesSet();
                listener.start();
                containers.add(listener);
            }
            var service = new VideoDiscussion(db,access,inbox,one);
            BlockingQueue<String> first = new LinkedBlockingQueue<>(), second = new LinkedBlockingQueue<>();
            var a = client(one,first);
            var b = client(two,second);
            assertThrows(IllegalStateException.class, () -> write(() -> {
                service.bullet(V,8,"回滚",0,null);
                throw new IllegalStateException();
            }));
            var bullet = run(() -> service.bullet(V,8,"弹幕",18000,"#AABBCC"));
            long bid = Long.parseLong(bullet.get("id").toString());
            for (var queue : List.of(first,second)) {
                var message = new ObjectMapper().readTree(queue.poll(4,TimeUnit.SECONDS));
                assertEquals("弹幕",message.path("text").asText());
                assertEquals(18000,message.path("atMs").asInt());
            }
            assertEquals(1,((List<?>)service.bullets(V,18000,18001,0).get("items")).size());
            assertEquals(0,((List<?>)service.bullets(V,0,18000,0).get("items")).size());
            fails(400, () -> service.bullet(V,7,"越界",36000,null));
            fails(403, () -> service.remove(V,"danmaku",7,bid));
            write(() -> service.remove(V,"danmaku",9,bid));
            assertTrue(second.poll(4,TimeUnit.SECONDS).contains("danmaku.remove"));
            long root = Long.parseLong(run(() -> service.comment(V,8,"评论",null)).get("id").toString());
            long reply = Long.parseLong(run(() -> service.comment(V,7,"回复",root)).get("id").toString());
            run(() -> service.comment(V,8,"再回复",reply));
            assertEquals(2,service.comments(V,null,root,"latest",1,20).total());
            fails(404, () -> service.comment(W,8,"跨视频",root));
            fails(403, () -> service.pin(V,8,root,true));
            write(() -> service.pin(V,7,root,true));
            for (boolean flag : List.of(true,true,false,true))
                assertEquals(flag ? 1 : 0,run(() -> service.like(V,7,root,flag)).get("likes"));
            assertEquals(List.of(7L,8L,7L,8L),alerts.stream().map(NotificationMessage::getUserId).toList());
            assertTrue(alerts.stream().allMatch(m -> V.equals(m.getVideoId()) && m.getArticleId()==null));
            var top = service.comments(V,7L,0,"hot",1,20).items().getFirst();
            assertEquals(true,top.get("liked"));
            assertEquals(true,top.get("pinned"));
            assertEquals(Long.toString(root),service.detail(V,null,reply).get("rootId"));
            assertEquals(false,service.detail(V,null,root).get("liked"));
            assertEquals(2,((Number)top.get("replies")).intValue());
            for (int i=0;i<2;i++) write(() -> service.report(V,"comments",7,root,"举报"));
            fails(403, () -> service.reports(7,1,20));
            assertEquals(1,service.reports(9,1,20).total());
            long rid = Long.parseLong(service.reports(9,1,20).items().getFirst().get("id").toString());
            write(() -> service.resolve(9,rid,"remove"));
            fails(409, () -> service.resolve(9,rid,"dismiss"));
            assertEquals(0,service.comments(V,null,0,"latest",1,20).total());
            fails(404, () -> service.comments(V,null,root,"latest",1,20));
            fails(404, () -> service.like(V,8,reply,true));
            fails(404, () -> service.detail(V,null,reply));
            one.limit(9,"test",1);
            fails(429, () -> two.limit(9,"test",1));
            db.update("UPDATE media_item SET published_at=NULL WHERE id=?",V);
            fails(404, () -> service.bullets(V,0,10,0));
            fails(404, () -> service.comment(V,7,"下架",null));
            one.heartbeat();
            two.heartbeat();
            verify(a).close(any(CloseStatus.class));
            verify(b).close(any(CloseStatus.class));
        } finally {
            for (var container : containers) container.destroy();
            redis.destroy();
        }
    }
}
