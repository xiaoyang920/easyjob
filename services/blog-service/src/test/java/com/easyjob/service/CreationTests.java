package com.easyjob.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.extension.spring.MybatisSqlSessionFactoryBean;
import com.easyjob.exception.BusinessException;
import com.easyjob.mapper.CreationMapper;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.SingleConnectionDataSource;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class CreationTests {
    @Test void checksScopeBeforeReadingAnything() {
        var mapper = mock(CreationMapper.class);
        var access = mock(ArticleAccessService.class);
        var service = new CreationService(mapper, access);
        assertThrows(BusinessException.class, () -> service.list(null, false, "video", null, 1, 20));
        assertThrows(BusinessException.class, () -> service.list(7L, true, "all", 1, 1, 20));
        when(access.isAdmin(9L)).thenReturn(true);
        assertThrows(BusinessException.class, () -> service.list(9L, true, "all", 0, 1, 20));
        assertThrows(BusinessException.class, () -> service.list(7L, false, "other", 0, 1, 20));
        assertThrows(BusinessException.class, () -> service.list(7L, false, "video", 0, 0, 20));
        verifyNoInteractions(mapper);
    }

    // Uses the disposable media integration schema (074,075,085,086,087,088). Work stays on one connection.
    @Test
    @EnabledIfEnvironmentVariable(named="MEDIA_TEST_URL", matches="jdbc:mysql://127[.]0[.]0[.]1:[0-9]+/easyjob_media_test[?].+")
    void mysqlCombinedPageAndReviewPrivacy() throws Exception {
        var ds = new SingleConnectionDataSource(System.getenv("MEDIA_TEST_URL"), System.getenv("MEDIA_TEST_USER"),
                System.getenv("MEDIA_TEST_PASSWORD"), true);
        // Bind JdbcTemplate and MyBatis to one transaction so mapper reads cannot commit the fixture.
        var manager = new DataSourceTransactionManager(ds);
        var transaction = manager.getTransaction(null);
        try {
            var jdbc = new JdbcTemplate(ds);
            jdbc.execute("CREATE TEMPORARY TABLE user_info(user_id BIGINT PRIMARY KEY,nick_name VARCHAR(30))");
            jdbc.execute("CREATE TEMPORARY TABLE article_info(article_id BIGINT,deleted INT,status INT,published_revision_id BIGINT)");
            jdbc.execute("""
                CREATE TEMPORARY TABLE article_revision(revision_id BIGINT, article_id BIGINT, author_id BIGINT,
                    lock_version BIGINT, state TINYINT, payload JSON, is_current INT, deleted INT, review_reason VARCHAR(1000),
                    updated_at DATETIME(3), submitted_at DATETIME(3)) DEFAULT CHARSET=utf8mb4
                """);
            jdbc.update("INSERT INTO user_info VALUES (7,'作者')");
            jdbc.update("""
                INSERT INTO article_revision VALUES
                    (1,11,7,1,0,JSON_OBJECT('title','文章'),1,0,'',FROM_UNIXTIME(100),NULL),
                    (2,12,8,1,0,JSON_OBJECT('title','他人'),1,0,'',FROM_UNIXTIME(110),NULL),
                    (3,13,7,1,1,JSON_OBJECT('title','待审'),1,0,'',FROM_UNIXTIME(120),FROM_UNIXTIME(119))
                """);
            jdbc.update("""
                INSERT INTO media_item(id,owner_id,name,size,hashes,status,kind,created,video_title,
                    video_updated_at,video_draft,review_status,published_at,submitted_at)
                VALUES (REPEAT('b',32),7,'test',1,JSON_ARRAY(),'ready','video',1,'已公开',
                    150000,JSON_OBJECT('title','私密修改','summary','未提交'),'approved',130,129)
                """);
            var bean = new MybatisSqlSessionFactoryBean();
            bean.setDataSource(ds);
            bean.setConfiguration(new MybatisConfiguration());
            bean.setMapperLocations(new ClassPathResource("mapper/CreationMapper.xml"));
            var mapper = new SqlSessionTemplate(bean.getObject()).getMapper(CreationMapper.class);
            var filter = new CreationMapper.Filter(7,false,"all",null,0,2);
            assertEquals(3, mapper.count(filter));
            var video = mapper.list(filter).getFirst();
            assertEquals("published", video.get("publicationStatus"));
            assertEquals("未提交", video.get("summary"));
            assertNull(mapper.list(filter).getLast().get("publicationStatus"));
            assertEquals(0, ((Number)video.get("state")).intValue());
            assertEquals(129000L, ((Number)video.get("submittedAt")).longValue());
            assertEquals(List.of("私密修改","待审"), mapper.list(filter).stream().map(x -> x.get("title")).toList());
            assertEquals("文章", mapper.list(new CreationMapper.Filter(7,false,"all",0,1,1)).getFirst().get("title"));
            assertEquals("已公开", mapper.list(new CreationMapper.Filter(7,false,"video",2,0,10)).getFirst().get("title"));
            assertEquals(1, mapper.count(new CreationMapper.Filter(7,false,"article",0,0,10)));
            assertEquals("已公开", mapper.list(new CreationMapper.Filter(9,true,"all",2,0,10)).getFirst().get("title"));
            assertEquals("待审", mapper.list(new CreationMapper.Filter(9,true,"all",1,0,10)).getFirst().get("title"));
            jdbc.update("UPDATE media_item SET review_status='rejected',video_removed=TRUE,published_at=NULL WHERE id=REPEAT('b',32)");
            var removed = mapper.list(new CreationMapper.Filter(7,false,"video",0,0,10)).getFirst();
            assertEquals("removed", removed.get("publicationStatus"));
            assertEquals("私密修改", removed.get("title"));
        } finally {
            try {
                manager.rollback(transaction);
            } finally {
                ds.destroy();
            }
        }
    }
}
