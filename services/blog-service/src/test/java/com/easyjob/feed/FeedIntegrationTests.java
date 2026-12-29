package com.easyjob.feed;

import com.easyjob.mapper.RecommendationFeedbackMapper;
import com.easyjob.mapper.UserTagPreferenceMapper;
import com.easyjob.service.ArticleAccessService;
import com.easyjob.service.ArticlePreferenceService;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.apache.http.HttpHost;
import org.elasticsearch.client.Request;
import org.elasticsearch.client.RestClient;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.data.redis.connection.lettuce.LettuceConnectionFactory;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import java.time.Instant;
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

/** Run only in an isolated network with an empty test schema and disposable ES and Redis. */
@EnabledIfEnvironmentVariable(named="FEED_INTEGRATION_TEST",matches="true")
class FeedIntegrationTests {
    private static final String A = "a".repeat(32), B = "b".repeat(32);

    private static void put(RestClient es,String path,String body) throws Exception {
        var req = new Request("PUT",path);
        req.setJsonEntity(body);
        es.performRequest(req);
    }

    @Test void crossFormatSignalsAndPublicRecheck() throws Exception {
        var db = new JdbcTemplate(new DriverManagerDataSource(
                "jdbc:mysql://127.0.0.1:3306/easyjob_feed_test?useSSL=false&allowPublicKeyRetrieval=true",
                System.getenv("MEDIA_TEST_USER"), System.getenv("MEDIA_TEST_PASSWORD")));
        var redis = new LettuceConnectionFactory("127.0.0.1",6379);
        redis.afterPropertiesSet();
        try (var es = RestClient.builder(new HttpHost("127.0.0.1",9200)).build()) {
            var cache = new StringRedisTemplate(redis);
            long now = Instant.now().getEpochSecond();
            db.update("""
                    INSERT INTO article_info(article_id,user_id,title,create_time,publish_time,status,required_level) VALUES
                    (1,101,'Redis 教程',NOW(),NOW(),1,0),(2,102,'生活',NOW(),NOW(),1,0),
                    (3,103,'高级',NOW(),NOW(),1,9),(4,104,'私有',NOW(),NOW(),0,0)
                    """);
            db.update("INSERT INTO article_tag(tag_id,tag_name) VALUES (1,'Java')");
            db.update("INSERT INTO article_tag_relation(article_id,tag_id) VALUES(2,1)");
            db.update("""
                    INSERT INTO media_item(id,owner_id,name,size,hashes,status,kind,created,duration,
                    review_status,review_version,published_at,video_title,video_topic,video_tags)
                    VALUES (?,101,'private.mp4',1,'[]','ready','video',?,10,'approved',1,?,'数据库','后端','["Redis"]'),
                           (?,102,'private.mp4',1,'[]','ready','video',?,10,'approved',1,?,'Java 开发','后端','[]')
                    """,A,now,now,B,now,now);

            var tagMapper = mock(UserTagPreferenceMapper.class);
            when(tagMapper.selectTopTagIds(7L,8)).thenReturn(List.of(1L));
            var profile = new FeedProfile(db,cache,mock(ArticlePreferenceService.class),tagMapper);
            var access = mock(ArticleAccessService.class);
            when(access.reader(any())).thenReturn(new ArticleAccessService.Reader(0,false));
            var feed = new HomeFeed(new FeedRecall(es,new ObjectMapper()),profile,new FeedStore(db),access);
            var mapper = mock(RecommendationFeedbackMapper.class);
            when(mapper.lockActiveUser(7L)).thenReturn(List.of(Map.of()));
            var feedback = new VideoFeedback(db,mapper);
            var guest = feed.page(null,"all",1,12);
            assertEquals(Map.of("video","mysql","article","mysql"),guest.sources());
            assertEquals(4,guest.items().size());
            assertFalse(guest.items().toString().contains("private.mp4"));
            put(es,"/article","""
                    {"mappings":{"properties":{"publishTime":{"type":"date"},"articleId":{"type":"long"}}}}
                    """);
            for (int i=1;i<=2;i++) put(es,"/article/_doc/"+i+"?refresh=true",
                    "{\"articleId\":"+i+",\"status\":1,\"title\":\"Redis\",\"publishTime\":"+now*1000+",\"viewCount\":0}");
            assertEquals(Map.of("video","mysql","article","elasticsearch"),feed.page(null,"all",1,12).sources());
            put(es,"/easyjob-videos-v1","""
                    {"mappings":{"properties":{"published":{"type":"long"},"id":{"type":"keyword"}}}}
                    """);
            for (String id : List.of(A,B)) put(es,"/easyjob-videos-v1/_doc/"+id+"?refresh=true",
                    "{\"id\":\""+id+"\",\"revision\":1,\"title\":\"Java\",\"published\":"+now+",\"views\":0}");
            cache.opsForZSet().add("feed:watched:7",A,now);
            var result = feed.page(7L,"all",1,12);
            assertEquals(Map.of("video","elasticsearch","article","elasticsearch"),result.sources());
            assertEquals(4,result.items().size());
            assertEquals(B,feed.page(7L,"video",1,12).items().getFirst().id());
            cache.opsForZSet().add("feed:watched:8",A,now);
            assertTrue(feed.page(8L,"article",1,12).items().getFirst().reason().contains("观看"));
            assertTrue(feed.page(7L,"video",1,12).items().getFirst().reason().contains("阅读"));
            assertTrue(feed.page(null,"article",1,12).items().stream().noneMatch(e -> e.reason().contains("观看")));
            feedback.save(7L,A,"hide_author");
            assertEquals(1,feedback.list(7L).size());
            assertEquals(2,feed.page(7L,"all",1,12).items().size());
            assertEquals(4,feed.page(8L,"all",1,12).items().size());
            feedback.save(7L,A,"not_interested");
            assertEquals(3,feed.page(7L,"all",1,12).items().size());
            feedback.remove(7L,A);
            db.update("INSERT INTO recommendation_feedback(user_id,article_id,target_author_id,kind) VALUES (7,2,102,'hide_author')");
            assertEquals(List.of(A),feed.page(7L,"video",1,12).items().stream().map(FeedRanker.Entry::id).toList());
            db.update("UPDATE media_item SET published_at=NULL WHERE id=?",A);
            db.update("UPDATE article_info SET deleted=1 WHERE article_id=1");
            assertTrue(feed.page(7L,"all",1,12).items().isEmpty());
            assertEquals(2,feed.page(null,"all",1,12).items().size());
        } finally {
            redis.destroy();
        }
    }
}
