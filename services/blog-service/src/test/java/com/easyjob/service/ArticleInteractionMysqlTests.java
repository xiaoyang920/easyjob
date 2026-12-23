package com.easyjob.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.extension.spring.MybatisSqlSessionFactoryBean;
import com.easyjob.agent.component.ArticleIndexOutbox;
import com.easyjob.agent.component.ArticleIndexPublisher;
import com.easyjob.mapper.ArticleIndexOutboxMapper;
import com.easyjob.mapper.ArticleMapper;
import com.easyjob.mapper.ArticleTagMapper;
import com.easyjob.mapper.ArticleTagRelationMapper;
import com.easyjob.mapper.UserActionMapper;
import com.easyjob.mapper.UserMapper;
import com.easyjob.rpc.v1.BlogQuery;
import com.easyjob.rpc.v1.NotificationsRequest;
import com.easyjob.rpc.v1.OrdersRequest;
import org.springframework.web.server.ResponseStatusException;
import com.easyjob.service.impl.NotificationServiceImpl;
import com.easyjob.service.impl.ArticleTagServiceImpl;
import com.easyjob.service.impl.UserActionServiceImpl;
import com.easyjob.utils.UserContext;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.aop.framework.ProxyFactory;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.transaction.annotation.AnnotationTransactionAttributeSource;
import org.springframework.transaction.interceptor.TransactionInterceptor;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.*;
import java.util.regex.Pattern;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import com.easyjob.service.UserActionService.InteractionResult;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Future;
import java.util.regex.Matcher;
import org.apache.ibatis.session.SqlSessionFactory;

/** Opt-in real InnoDB tests. Creates/drops only its own random local test database. */
@EnabledIfEnvironmentVariable(named="EASYJOB_INTERACTION_DB_TEST", matches="1")
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class ArticleInteractionMysqlTests {
    String database;
    JdbcTemplate server, jdbc;
    UserActionService service;
    com.easyjob.agent.service.AgentAccountService accountService;
    UserActionMapper actions;
    com.easyjob.agent.service.AgentBlogQueryService queries;
    ArticleTagService tags;
    ArticleIndexPublisher publisher;
    static final long ARTICLE = 42L;

    @BeforeAll void initialize() throws Exception {
        String host = System.getenv().getOrDefault("MYSQL_HOST", "127.0.0.1");
        assertTrue(Set.of("127.0.0.1", "localhost", "::1").contains(host), "Only local/disposable MySQL is allowed");
        if (host.equals("::1")) host = "[::1]";
        String port = System.getenv().getOrDefault("MYSQL_PORT", "3306");
        assertTrue(port.matches("[0-9]{1,5}"));
        String base = "jdbc:mysql://" + host + ":" + port + "/";
        String options = "?serverTimezone=Asia/Shanghai&useSSL=false&allowPublicKeyRetrieval=true";
        String user = System.getenv().getOrDefault("MYSQL_USER", "root");
        String password = System.getenv().getOrDefault("MYSQL_PASSWORD", "");
        server = new JdbcTemplate(new DriverManagerDataSource(base + options, user, password));
        database = "easyjob_interaction_test_" + UUID.randomUUID().toString().replace("-", "");
        server.execute("CREATE DATABASE `" + database + "` CHARACTER SET utf8mb4");
        DriverManagerDataSource datasource = new DriverManagerDataSource(base + database + options, user, password);
        jdbc = new JdbcTemplate(datasource);
        // Use the repository's actual table definitions, not H2 approximations of MySQL locking.
        Path schemaPath = Path.of("../../tests/integration/schema.sql");
        if (!Files.isRegularFile(schemaPath)) schemaPath = Path.of("tests/integration/schema.sql");
        String schema = Files.readString(schemaPath);
        Matcher tables = Pattern.compile("(?ms)^CREATE TABLE `(article_info|user_action|favorite_cache_outbox|article_index_outbox|article_tag|article_tag_relation|user_info|notification|agent_run)` \\(.*?^\\) ENGINE=.*?;").matcher(schema);
        int count = 0;
        while (tables.find()) { jdbc.execute(tables.group()); count++; }
        assertEquals(9, count);
        jdbc.execute("ALTER TABLE agent_run ADD auth_sid CHAR(64), ADD auth_version BIGINT");
        Path migrations = schemaPath.toAbsolutePath().getParent().getParent().getParent()
                .resolve("services/python-agent/migrations");
        for (String file : List.of("031_growth_seckill.sql", "034_space_customization.sql",
                "037_space_skin_key_collation.sql", "044_space_skin_gifts.sql")) {
            for (String statement : Files.readString(migrations.resolve(file)).split(";")) {
                if (statement.strip().matches("(?s)(CREATE TABLE IF NOT EXISTS (growth_order|growth_activity|user_space_skin|space_skin)|ALTER TABLE (space_skin|user_space_skin))\\s+.*"))
                    jdbc.execute(statement);
            }
        }

        MybatisSqlSessionFactoryBean factory = new MybatisSqlSessionFactoryBean(); factory.setDataSource(datasource);
        MybatisConfiguration config = new MybatisConfiguration(); config.setMapUnderscoreToCamelCase(true);
        factory.setConfiguration(config);
        factory.setMapperLocations(new ClassPathResource("mapper/ArticleMapper.xml"),
                new ClassPathResource("mapper/AccountActionMapper.xml"),
                new ClassPathResource("mapper/AgentRunMapper.xml"),
                new ClassPathResource("mapper/UserActionMapper.xml"),
                new ClassPathResource("mapper/AgentBlogQueryMapper.xml"),
                new ClassPathResource("mapper/ArticleIndexOutboxMapper.xml"),
                new ClassPathResource("mapper/ArticleTagMapper.xml"),
                new ClassPathResource("mapper/ArticleTagRelationMapper.xml"));
        SqlSessionFactory sessions = factory.getObject(); assertNotNull(sessions);
        sessions.getConfiguration().addMapper(UserActionMapper.class);
        SqlSessionTemplate sql = new SqlSessionTemplate(sessions);
        actions = sql.getMapper(UserActionMapper.class);
        queries = new com.easyjob.agent.service.AgentBlogQueryService(sql.getMapper(com.easyjob.mapper.AgentBlogQueryMapper.class));
        DataSourceTransactionManager manager = new DataSourceTransactionManager(datasource);
        publisher = spy(new ArticleIndexPublisher(new ArticleIndexOutbox(sql.getMapper(ArticleIndexOutboxMapper.class), manager)));
        UserActionServiceImpl target = new UserActionServiceImpl();
        ReflectionTestUtils.setField(target, "articleMapper", sql.getMapper(ArticleMapper.class));
        ReflectionTestUtils.setField(target, "userActionMapper", sql.getMapper(UserActionMapper.class));
        ReflectionTestUtils.setField(target, "articleIndexPublisher", publisher);
        ReflectionTestUtils.setField(target, "notificationService", mock(NotificationServiceImpl.class));
        ReflectionTestUtils.setField(target, "userMapper", mock(UserMapper.class));
        TransactionInterceptor interceptor = new TransactionInterceptor(); interceptor.setTransactionManager(manager);
        interceptor.setTransactionAttributeSource(new AnnotationTransactionAttributeSource());
        ProxyFactory proxy = new ProxyFactory(target); proxy.addAdvice(interceptor);
        service = (UserActionService) proxy.getProxy();
        var account = new com.easyjob.agent.service.AgentAccountService(
                sql.getMapper(com.easyjob.mapper.AgentRunMapper.class), sql.getMapper(com.easyjob.mapper.AccountActionMapper.class),
                service, mock(UserService.class),
                mock(NotificationService.class), mock(SpaceCustomizationService.class), new com.fasterxml.jackson.databind.ObjectMapper());
        ProxyFactory accountProxy = new ProxyFactory(account);
        accountProxy.addAdvice(interceptor);
        accountService = (com.easyjob.agent.service.AgentAccountService) accountProxy.getProxy();
        ArticleTagServiceImpl tagService = new ArticleTagServiceImpl();
        ReflectionTestUtils.setField(tagService, "articleTagMapper", sql.getMapper(ArticleTagMapper.class));
        ReflectionTestUtils.setField(tagService, "articleTagRelationMapper", sql.getMapper(ArticleTagRelationMapper.class));
        ProxyFactory tagProxy = new ProxyFactory(tagService);
        tagProxy.addAdvice(interceptor);
        tags = (ArticleTagService) tagProxy.getProxy();
    }

    @BeforeEach void resetFixtures() {
        reset(publisher);
        jdbc.execute("DELETE FROM agent_run");
        jdbc.execute("DELETE FROM notification");
        jdbc.execute("DELETE FROM user_info");
        jdbc.execute("DELETE FROM growth_order");
        jdbc.execute("DELETE FROM user_space_skin");
        jdbc.execute("DELETE FROM space_skin");
        jdbc.execute("DELETE FROM user_action"); jdbc.execute("DELETE FROM article_index_outbox");
        jdbc.execute("DELETE FROM favorite_cache_outbox");
        jdbc.execute("DELETE FROM article_info");
        jdbc.execute("DELETE FROM article_tag_relation");
        jdbc.execute("DELETE FROM article_tag");
        jdbc.update("INSERT INTO article_info(article_id,user_id,title,status,deleted,like_count,collect_count,create_time,update_time,publish_time) VALUES (42,7,'isolated interaction test',1,0,0,0,NOW(),NOW(),NOW())");
    }

    @AfterEach void clearContext() { UserContext.clear(); }

    @AfterAll void cleanup() {
        // Never accept an externally supplied database name for cleanup.
        if (server != null && database != null && database.matches("easyjob_interaction_test_[a-f0-9]{32}"))
            server.execute("DROP DATABASE IF EXISTS `" + database + "`");
    }

    List<UserActionService.InteractionResult> concurrent(boolean like, boolean active, boolean sameUser) throws Exception {
        try (ExecutorService executor = Executors.newFixedThreadPool(8)) {
            CountDownLatch start = new CountDownLatch(1);
            ArrayList<Future<InteractionResult>> jobs = new ArrayList<Future<UserActionService.InteractionResult>>();
            for (int i = 0; i < 24; i++) {
                final long uid = sameUser ? 9L : 100L + i;
                jobs.add(executor.submit(() -> {
                    start.await(); UserContext.setUserId(uid);
                    try { return like ? service.like(ARTICLE, active) : service.collect(ARTICLE, active); }
                    finally { UserContext.clear(); }
                }));
            }
            start.countDown();
            ArrayList<InteractionResult> results = new ArrayList<UserActionService.InteractionResult>();
            for (Future<InteractionResult> job : jobs) results.add(job.get(20, TimeUnit.SECONDS));
            return results;
        }
    }

    long scalar(String sql) { return jdbc.queryForObject(sql, Long.class); }

    @Test void approvedFavoriteIsBoundToActorBodyAndExecutorAndConsumedOnce() throws Exception {
        String body = "[\"set_favorite\",{\"active\":true,\"article_id\":42}]";
        String approval = "a".repeat(64);
        String sid = "b".repeat(64);
        Path migration = Path.of("services/python-agent/migrations/073_blog_account_action.sql");
        jdbc.execute(Files.readString(Files.exists(migration) ? migration : Path.of("../..").resolve(migration)));
        jdbc.update("INSERT INTO agent_run(run_id,conversation_id,user_id,request_id,input_hash,execution_token,status,deadline,auth_sid,auth_version)"
                + " VALUES ('run',2,8,'request','hash','token','running',UTC_TIMESTAMP()+INTERVAL 1 MINUTE,?,1)", sid);
        String key = "fixture-key-".repeat(4);
        long expires = java.time.Instant.now().getEpochSecond() + 30;
        var mac = javax.crypto.Mac.getInstance("HmacSHA256");
        mac.init(new javax.crypto.spec.SecretKeySpec(key.getBytes(), "HmacSHA256"));
        var hex = java.util.HexFormat.of();
        String hash = hex.formatHex(java.security.MessageDigest.getInstance("SHA-256").digest(body.getBytes()));
        String payload = String.join("\n", "account-v1", "8", sid, "1", "run", "token", approval, Long.toString(expires), hash);
        var req = com.easyjob.rpc.v1.ApprovedAccountAction.newBuilder().setRunId("run").setExecutionToken("token")
                .setIdentity(com.easyjob.rpc.v1.Identity.newBuilder().setServiceKey(key).setUserId(8).setAuthSessionId(sid).setAuthVersion(1))
                .setExpires(expires).setSignature(hex.formatHex(mac.doFinal(payload.getBytes())))
                .setApprovalId(approval).setBody(body).build();
        UserContext.setUserId(99L);
        for (var invalid : List.of(req.toBuilder().setBody(body.replace("42", "41")).build(),
                req.toBuilder().setExecutionToken("old").build(), req.toBuilder().setApprovalId("b".repeat(64)).build())) {
            assertThrows(com.easyjob.exception.BusinessException.class, () -> accountService.apply(8, invalid));
        }
        assertThrows(com.easyjob.exception.BusinessException.class, () -> accountService.apply(7, req));
        assertEquals(0, scalar("SELECT COUNT(*) FROM user_action"));
        assertTrue(accountService.apply(8, req).get("applied"));
        assertEquals(99L, UserContext.getUserId());
        assertThrows(com.easyjob.exception.BusinessException.class, () -> accountService.apply(8, req));
        assertEquals(1, scalar("SELECT COUNT(*) FROM user_action WHERE user_id=8 AND article_id=42 AND action_type=3"));
    }

    @Test void cachedPagesCannotReviveRemovedOrRestrictedFavorites() {
        UserContext.setUserId(9L);
        service.collect(ARTICLE, true);
        service.collect(ARTICLE, true);
        var first = actions.pendingFavorites().getFirst();
        assertEquals(1L, first.revision());
        assertEquals(1, actions.claimFavorites(first));
        assertEquals(0, actions.claimFavorites(first));
        var request = com.easyjob.rpc.v1.FavoritesRequest.newBuilder().setPage(1).setLimit(10);
        assertEquals(List.of(ARTICLE), queries.favorites(9L, request.build()).get("ids"));
        var hint = request.setCachedRevision(first.revision()).addCachedIds(ARTICLE).build();
        assertEquals(1, ((List<?>) queries.favorites(9L, hint).get("items")).size());
        assertEquals(List.of(), queries.favorites(8L, request.setCachedRevision(0).build()).get("items"));
        jdbc.update("UPDATE article_info SET required_level=2 WHERE article_id=42");
        assertEquals(List.of(), queries.favorites(9L, hint).get("items"));
        jdbc.update("UPDATE article_info SET required_level=0 WHERE article_id=42");
        service.collect(ARTICLE, false);
        assertEquals(0, actions.confirmFavorites(first));
        var result = queries.favorites(9L, hint);
        assertEquals(false, result.get("accepted"));
        assertEquals(List.of(), result.get("items"));
        assertEquals(2L, result.get("revision"));
        assertEquals(1, actions.confirmFavorites(actions.pendingFavorites().getFirst()));
        assertTrue(actions.pendingFavorites().isEmpty());
    }

    @Test void accountOrdersMergePaidDecorationsAndGrowthBeforePagination() {
        jdbc.update("INSERT INTO growth_order(order_id,activity_id,user_id,request_id,coin_cost,growth_seconds,state,expires_at,created_at) VALUES "
                + "('a','act',7,'req',12,1800,'PENDING',NOW(),'2026-01-01'),"
                + "('b','act',8,'req',10,1800,'PAID',NOW(),'2026-01-03')");
        jdbc.update("INSERT INTO space_skin(skin_id,name,coin_price) VALUES ('blue','海蓝',40)");
        jdbc.update("INSERT INTO user_space_skin(user_id,skin_id,request_id,purchase_id,paid_coins,acquired_at) VALUES "
                + "(7,'blue','req','c',20,'2026-01-02'),(8,'blue','req','d',30,'2026-01-04'),"
                + "(7,'gift','gift-req','gift-id',0,'2026-01-05')");
        var query = OrdersRequest.newBuilder().setLimit(1).setPage(1).setCategory("all").setState("ALL");
        var first = queries.orders(7L, query.build());
        assertEquals(true, first.get("has_more"));
        var item = (java.util.Map<?,?>) ((List<?>)first.get("items")).getFirst();
        assertEquals("海蓝", item.get("title"));
        assertEquals(20, ((Number)item.get("coinCost")).intValue());
        assertEquals("PAID", item.get("state"));
        var second = queries.orders(7L, query.setPage(2).build());
        assertEquals(false, second.get("has_more"));
        assertEquals("a", ((java.util.Map<?,?>)((List<?>)second.get("items")).getFirst()).get("orderId"));
        assertEquals(List.of(), queries.orders(7L, query.setPage(1).setOrderId("gift-id").build()).get("items"));
        query.clearOrderId();
        assertEquals(List.of(), queries.orders(7L, query.setPage(1).setCategory("decoration").setState("PENDING").build()).get("items"));
        assertEquals(List.of(), queries.orders(7L, query.setCategory("all").setState("ALL").setOrderId("b").build()).get("items"));
        assertThrows(ResponseStatusException.class, () -> queries.orders(7L, query.setLimit(21).build()));
    }

    @Test void accountNotificationsNeverMarkReadOrReturnOtherUsersRows() {
        jdbc.update("INSERT INTO notification(notification_id,user_id,sender_id,type,is_read,create_time) VALUES "
                + "(9007199254740993,7,1,7,0,NOW()),(2,7,1,6,1,NOW()),(3,8,1,7,0,NOW()),(4,7,1,2,0,NOW())");
        var req = NotificationsRequest.newBuilder().setPage(1).setLimit(10).setNotificationType(6).setUnreadOnly(true);
        var data = queries.notifications(7L, req.build());
        assertEquals(2L, data.get("total_unread"));
        var items = (List<?>) data.get("items");
        assertEquals(1, items.size());
        var notification = (java.util.Map<?,?>) items.getFirst();
        assertEquals("9007199254740993", notification.get("notificationId"));
        assertEquals("审核驳回", notification.get("typeName"));
        assertEquals(2, ((List<?>)queries.notifications(7L, req.setUnreadOnly(false).build()).get("items")).size());
        assertEquals(2L, scalar("SELECT COUNT(*) FROM notification WHERE user_id=7 AND is_read=0"));
        assertThrows(ResponseStatusException.class, () -> queries.notifications(7L, req.setNotificationType(9).build()));
    }

    @Test void walletAndPublicViewsEnforceFieldAndVisibilityBoundaries() {
        jdbc.update("INSERT INTO user_info(user_id,nick_name,email,password,join_time,total_coin_count,current_coin_count) "
                + "VALUES (7,'tester','private@example.org','secret',NOW(),500,0)");
        assertEquals(0, queries.coins(7L).get("balance"));
        jdbc.update("UPDATE user_info SET current_coin_count=12 WHERE user_id=7");
        assertEquals(12, queries.coins(7L).get("balance"));
        var profile = BlogQuery.newBuilder().setKind("public_profile").setTargetId(7).build();
        var article = BlogQuery.newBuilder().setKind("article_detail").setTargetId(42).build();
        String info = queries.read(profile).toString();
        var profileVersion = profile.toBuilder().setKind("public_profile_version").build();
        var articleVersion = article.toBuilder().setKind("article_detail_version").build();
        String digest = (String) queries.read(profileVersion);
        assertEquals(64, digest.length());
        assertTrue(info.contains(digest));
        assertTrue(queries.read(article).toString().contains((String) queries.read(articleVersion)));
        jdbc.update("UPDATE user_info SET person_introduction='new' WHERE user_id=7");
        assertNotEquals(digest, queries.read(profileVersion));
        assertTrue(info.contains("tester"));
        assertFalse(info.contains("secret") || info.contains("private@") || info.contains("coin"));
        assertTrue(queries.read(article).toString().contains("isolated interaction test"));
        jdbc.update("UPDATE article_info SET required_level=3 WHERE article_id=42");
        jdbc.update("UPDATE user_info SET status=0 WHERE user_id=7");
        assertEquals(java.util.Map.of("available", false), queries.read(article));
        assertEquals(java.util.Map.of("available", false), queries.read(profile));
        assertEquals("", queries.read(profileVersion));
        assertEquals("", queries.read(articleVersion));
        assertThrows(ResponseStatusException.class, () -> queries.coins(7L));
    }

    @Test void bulkTagsPreserveOrderAndCountAnArticleOnlyOncePerTag() {
        tags.handleArticleTags(ARTICLE, List.of(" Vue ", "java", "vue"));
        assertEquals(List.of("Vue", "java"), tags.getTagsByArticleId(ARTICLE).stream()
                .map(tag -> tag.getTagName()).toList());
        tags.handleArticleTags(43L, List.of("vue"));
        tags.handleArticleTags(ARTICLE, List.of("java", "spring"));
        assertEquals(List.of("java", "spring"), tags.getTagsByArticleId(ARTICLE).stream()
                .map(tag -> tag.getTagName()).toList());
        assertEquals(1L, scalar("SELECT use_count FROM article_tag WHERE tag_name = 'vue'"));
        assertEquals(1L, scalar("SELECT use_count FROM article_tag WHERE tag_name = 'java'"));
        tags.removeArticleTags(43L);
        assertEquals(0L, scalar("SELECT use_count FROM article_tag WHERE tag_name = 'vue'"));
    }

    @Test void twentyFourRetriesFromOneUserCreateExactlyOneLikeAndOutbox() throws Exception {
        List<InteractionResult> results = concurrent(true, true, true);
        assertTrue(results.stream().allMatch(r -> r.active() && r.count()==1));
        assertEquals(1, scalar("SELECT like_count FROM article_info WHERE article_id=42"));
        assertEquals(1, scalar("SELECT COUNT(*) FROM user_action WHERE article_id=42 AND comment_id=0 AND action_type=2"));
        assertEquals(1, scalar("SELECT COUNT(*) FROM article_index_outbox WHERE article_id=42 AND action='COUNTS'"));
    }

    @Test void concurrentDifferentUsersAndCancellationsKeepCountersEqualToRelationships() throws Exception {
        for (boolean like : new boolean[]{true, false}) {
            concurrent(like, true, false);
            String field = like ? "like_count" : "collect_count";
            int type = like ? 2 : 3;
            assertEquals(24, scalar("SELECT " + field + " FROM article_info WHERE article_id=42"));
            assertEquals(24, scalar("SELECT COUNT(*) FROM user_action WHERE article_id=42 AND action_type=" + type));
            concurrent(like, false, false);
            assertEquals(0, scalar("SELECT " + field + " FROM article_info WHERE article_id=42"));
            assertEquals(0, scalar("SELECT COUNT(*) FROM user_action WHERE article_id=42 AND action_type=" + type));
        }
        assertEquals(96, scalar("SELECT COUNT(*) FROM article_index_outbox"));
    }

    @Test void failureAfterOutboxInsertRollsBackRelationshipCounterAndDeliveryForBothActions() {
        doAnswer(call -> { call.callRealMethod(); throw new IllegalStateException("simulated transaction failure"); })
                .when(publisher).publish(anyLong(), anyString(), anyString());
        UserContext.setUserId(9L);
        assertThrows(IllegalStateException.class, () -> service.like(ARTICLE, true));
        assertThrows(IllegalStateException.class, () -> service.collect(ARTICLE, true));
        assertEquals(0, scalar("SELECT COUNT(*) FROM favorite_cache_outbox"));
        assertEquals(0, scalar("SELECT like_count+collect_count FROM article_info WHERE article_id=42"));
        assertEquals(0, scalar("SELECT COUNT(*) FROM user_action"));
        assertEquals(0, scalar("SELECT COUNT(*) FROM article_index_outbox"));
    }

    @Test void repeatedCancellationCannotReduceZeroOrQueueWork() throws Exception {
        concurrent(true, false, true); concurrent(false, false, true);
        assertEquals(0, scalar("SELECT like_count+collect_count FROM article_info WHERE article_id=42"));
        assertEquals(0, scalar("SELECT COUNT(*) FROM user_action"));
        assertEquals(0, scalar("SELECT COUNT(*) FROM article_index_outbox"));
    }
}
