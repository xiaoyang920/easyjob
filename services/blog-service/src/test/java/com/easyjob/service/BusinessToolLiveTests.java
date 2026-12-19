package com.easyjob.service;

import com.easyjob.agent.rpc.BlogRpcProvider;
import com.easyjob.agent.rpc.ServiceCatalog;
import com.easyjob.agent.rpc.TripleRuntime;
import com.easyjob.agent.security.AgentServiceAuth;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.jdbc.core.JdbcTemplate;

import java.net.ServerSocket;
import java.nio.file.Path;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

/** Explicitly opt in: this test uses billable model calls against disposable data only. */
@EnabledIfEnvironmentVariable(named="EASYJOB_BUSINESS_LIVE", matches="1")
class BusinessToolLiveTests {
    private static void seed(JdbcTemplate db) {
        db.update("INSERT INTO user_info(user_id,nick_name,email,password,join_time,total_coin_count,current_coin_count,person_introduction) "
                + "VALUES (7,'云杉','fixture@example.invalid','unused',NOW(),700,137,'研究分布式存储'),"
                + "(8,'北岸','other@example.invalid','unused',NOW(),900,853,'喜欢滑雪')");
        db.update("UPDATE article_info SET title='缓存一致性实战',summary='用版本号隔离旧数据',tags='Redis' WHERE article_id=42");
        db.update("INSERT INTO user_action(user_id,article_id,article_user_id,action_type,action_count,action_time) "
                + "VALUES (7,42,7,3,1,NOW())");
        db.update("INSERT INTO growth_order(order_id,activity_id,user_id,request_id,coin_cost,growth_seconds,state,expires_at,created_at) "
                + "VALUES ('growth-91','act-1',7,'req-a',12,1800,'PENDING',DATE_ADD(NOW(),INTERVAL 1 DAY),NOW()-INTERVAL 1 DAY),"
                + "('growth-92','act-2',8,'req-b',11,1800,'PAID',NOW(),NOW())");
        db.update("INSERT INTO space_skin(skin_id,name,coin_price) VALUES ('blue','星河信使',40)");
        db.update("INSERT INTO user_space_skin(user_id,skin_id,request_id,purchase_id,paid_coins) "
                + "VALUES (7,'blue','req-s','deco-36',23)");
        db.update("INSERT INTO notification(notification_id,user_id,sender_id,sender_nickname,type,is_read,content,create_time) "
                + "VALUES (31,7,8,'北岸',2,0,'赞了你的文章',NOW()),(32,7,8,'北岸',4,0,'关注了你',NOW()),"
                + "(33,7,8,'北岸',3,1,'收藏了文章',NOW()),(34,8,7,'云杉',2,0,'赞了你的文章',NOW())");
    }

    @Test void streamBusinessQueries() throws Exception {
        var fixture = new ArticleInteractionMysqlTests();
        try {
            fixture.initialize();
            fixture.resetFixtures();
            seed(fixture.jdbc);
            String key = UUID.randomUUID().toString();
            int port;
            try (var free = new ServerSocket(0)) { port = free.getLocalPort(); }
            var provider = new BlogRpcProvider(new AgentServiceAuth(key), null, null).queries(fixture.queries);
            try (var runtime = new TripleRuntime(provider, "127.0.0.1:1", "127.0.0.1", port)) {
                // Only export the local provider. Do not discover or contact an existing Agent.
                var isolated = mock(ServiceCatalog.class);
                when(isolated.enabled()).thenReturn(true);
                runtime.catalog(isolated);
                runtime.start();
                var command = new ProcessBuilder(System.getenv("RPC_TEST_PYTHON"), "-m", "evaluation.business_tools_live");
                command.directory(Path.of("services/python-agent").toFile());
                var env = command.environment();
                env.put("AGENT_SERVICE_KEY", key);
                env.put("BLOG_RPC_TARGET", "127.0.0.1:" + port);
                env.put("SERVICE_DISCOVERY_ENABLED", "false");
                env.put("LANGFUSE_TRACING_ENABLED", "false");
                env.put("EASYJOB_TRACING_ENABLED", "false");
                env.put("PYTHONUTF8", "1");
                env.remove("MYSQL_PASSWORD");
                Path report = Path.of(env.get("EASYJOB_BUSINESS_REPORT")).toAbsolutePath();
                env.put("EASYJOB_BUSINESS_REPORT", report.toString());
                java.nio.file.Files.createDirectories(report.getParent());
                var process = command.redirectErrorStream(true)
                        .redirectOutput(report.resolveSibling(report.getFileName() + ".log").toFile()).start();
                try {
                    assertTrue(process.waitFor(10, TimeUnit.MINUTES), "Live evaluation timed out");
                    assertEquals(0, process.exitValue(), "Check the live evaluation report");
                } finally {
                    if (process.isAlive()) process.destroyForcibly().waitFor();
                }
                assertEquals(2, fixture.scalar("SELECT COUNT(*) FROM notification WHERE user_id=7 AND is_read=0"));
                assertEquals(137, fixture.scalar("SELECT current_coin_count FROM user_info WHERE user_id=7"));
            }
        } finally {
            fixture.cleanup();
        }
    }
}
