package com.easyjob.collab;

import com.easyjob.security.IdentityTokens.Principal;
import com.easyjob.security.SocketCredentials;
import com.easyjob.utils.UserContext;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.boot.web.embedded.tomcat.TomcatServletWebServerFactory;
import org.springframework.boot.web.servlet.context.AnnotationConfigServletWebServerApplicationContext;
import org.springframework.context.annotation.Bean;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.http.server.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.*;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.servlet.DispatcherServlet;
import org.springframework.web.socket.*;
import org.springframework.web.socket.config.annotation.*;
import org.springframework.web.socket.server.HandshakeInterceptor;

import java.net.InetAddress;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.*;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@EnabledIfEnvironmentVariable(named="EASYJOB_COLLAB_FIXTURE",matches="local-test")
class DraftCollabIntegrationTest {
    static final String origin="http://127.0.0.1:3196";
    static final List<String> tickets=List.of(UUID.randomUUID().toString(),UUID.randomUUID().toString(),
            UUID.randomUUID().toString(),UUID.randomUUID().toString());
    static DraftCollabStore store;

    @TestConfiguration
    @EnableWebSocket
    static class Fixture implements WebSocketConfigurer {
        @Bean TomcatServletWebServerFactory server() throws Exception {
            var factory=new TomcatServletWebServerFactory(0);
            factory.addContextCustomizers(c -> c.addServletContainerInitializer(new org.apache.tomcat.websocket.server.WsSci(),Set.of()));
            factory.setAddress(InetAddress.getByName("127.0.0.1"));
            return factory;
        }
        @Bean DispatcherServlet dispatcher(){return new DispatcherServlet();}
        @Override public void registerWebSocketHandlers(WebSocketHandlerRegistry registry){
            registry.addHandler(new DraftSocket(store),"/ws/draft").setAllowedOrigins(origin)
              .addInterceptors(new HandshakeInterceptor(){
                public boolean beforeHandshake(ServerHttpRequest req, ServerHttpResponse res, WebSocketHandler handler, Map<String,Object> attrs){
                    var token=SocketCredentials.bearer(req.getHeaders().getOrEmpty(SocketCredentials.HEADER));
                    if (token==null || !tickets.contains(token))return false;
                    var identity = new Principal(String.valueOf(tickets.indexOf(token)+1),"test",0,List.of());
                    ((ServletServerHttpRequest) req).getServletRequest().setAttribute(
                            com.easyjob.security.TrustedGatewayFilter.ATTRIBUTE, identity);
                    try {
                        return new com.easyjob.config.ChatHandshakeInterceptor().beforeHandshake(req,res,handler,attrs);
                    } catch (Exception e) {
                        throw new IllegalStateException(e);
                    }
                }
                public void afterHandshake(ServerHttpRequest req,ServerHttpResponse res,WebSocketHandler h,Exception e){}
            });
        }
    }
    @Test void isolatedDatabaseAndBrowsers() throws Exception {
        int port=Integer.parseInt(System.getenv("TEST_MYSQL_PORT"));
        var ds=new DriverManagerDataSource("jdbc:mysql://127.0.0.1:"+port+"/collab_test?allowPublicKeyRetrieval=true&useSSL=false","pilot",System.getenv("TEST_MYSQL_PASSWORD"));
        var db=new JdbcTemplate(ds);
        String ddl=Files.readString(Path.of("services/python-agent/migrations/072_article_collaboration.sql"));
        for(String stmt:ddl.split(";"))if(!stmt.isBlank())db.execute(stmt);
        var json=new ObjectMapper();
        db.execute("CREATE TABLE user_info(user_id BIGINT PRIMARY KEY,status INT,nick_name VARCHAR(30))");
        db.execute("INSERT INTO user_info VALUES (1,1,'作者'),(2,1,'编辑'),(3,1,'读者')");
        db.execute("CREATE TABLE article_info(article_id BIGINT PRIMARY KEY)");
        db.execute("""
                CREATE TABLE article_revision(revision_id BIGINT PRIMARY KEY,article_id BIGINT UNIQUE,
                author_id BIGINT,state INT,deleted INT,is_current INT,lock_version BIGINT,payload JSON,
                content_hash CHAR(64),updated_at DATETIME(3))
                """);
        String binding=Files.readString(Path.of("services/python-agent/migrations/073_bind_collab_draft.sql"));
        for(String stmt:binding.split(";"))if(!stmt.isBlank())db.execute(stmt);
        String sharing=Files.readString(Path.of("services/python-agent/migrations/074_collab_link_access.sql"));
        for(String stmt:sharing.split(";"))if(!stmt.isBlank())db.execute(stmt);
        String payload=json.writeValueAsString(Map.of("title","原始标题","tagNames",List.of("测试"),
                "categoryId","91","contentType",1,"content","<p>原始内容</p>"));
        db.update("INSERT INTO article_revision VALUES (5,42,1,0,0,1,0,?,?,NOW(),NULL)",payload,DraftCollabStore.hash(payload));
        var manager=new DataSourceTransactionManager(ds);
        store=new DraftCollabStore(db,new TransactionTemplate(manager),
                Integer.parseInt(System.getenv("COLLAB_ENGINE_PORT")),System.getenv("COLLAB_ENGINE_SECRET"));
        var rooms=new DraftRooms(db,manager,store);
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.start(2,42,5,0));
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.start(1,42,5,99));
        String session=rooms.start(1,42,5,0);
        assertEquals(session,rooms.start(1,42,5,0));
        rooms.change(1,session,2,"EDITOR");
        assertNull(rooms.sharing(1,session).token());
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.sharing(2,session));
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.setSharing(2,session,true));
        var mvc=MockMvcBuilders.standaloneSetup(new DraftRoomController(rooms,new DraftSocket(store))).build();
        String api="/api/collab/"+session;
        UUID invite;
        try {
            UserContext.setUserId(1L);
            var response=mvc.perform(put(api+"/sharing").contentType("application/json").content("{\"enabled\":true}"))
                    .andExpect(status().isOk()).andExpect(header().string("Cache-Control","no-store"))
                    .andReturn().getResponse();
            invite=UUID.fromString(json.readTree(response.getContentAsByteArray()).path("data").path("token").asText());
            mvc.perform(get(api+"/sharing")).andExpect(jsonPath("$.data.token").value(invite.toString()));
            UserContext.setUserId(3L);
            // Role and identity in the request cannot change the authenticated recipient's grant.
            mvc.perform(post(api+"/join").contentType("application/json")
                    .content(json.writeValueAsBytes(Map.of("token",invite,"role","EDITOR","userId",1))))
                    .andExpect(jsonPath("$.code").value(200));
            UserContext.setUserId(1L);
            mvc.perform(get(api+"/members")).andExpect(jsonPath("$.data[2].viaLink").value(true))
                    .andExpect(jsonPath("$.data[2].role").value("VIEWER"));
        } finally {
            UserContext.clear();
        }
        assertNotEquals(session,invite.toString());
        assertEquals(invite.toString(),rooms.setSharing(1,session,true).token());
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.join(3,session,UUID.fromString(session)));
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.join(4,session,invite));
        rooms.join(3,session,invite);
        rooms.join(2,session,invite);
        assertEquals("EDITOR",rooms.members(1,session).get(1).role());
        assertTrue(rooms.members(1,session).get(2).viaLink());
        var pull=json.createObjectNode().put("session",session).put("type","pull").put("schema",3).put("base",-1);
        assertEquals("VIEWER",json.readTree(store.handle(3,pull).message()).path("role").asText());
        rooms.setSharing(1,session,false);
        assertThrows(DraftCollabStore.Denied.class,()->store.handle(3,pull));
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.join(3,session,invite));
        UUID nextInvite=UUID.fromString(rooms.setSharing(1,session,true).token());
        assertNotEquals(invite,nextInvite);
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.join(3,session,invite));
        rooms.join(3,session,nextInvite);
        rooms.change(1,session,3,"REVOKE");
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.join(3,session,nextInvite));
        rooms.setSharing(1,session,false);
        UUID lastInvite=UUID.fromString(rooms.setSharing(1,session,true).token());
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.join(3,session,lastInvite));
        rooms.change(1,session,3,"EDITOR");
        rooms.join(3,session,lastInvite);
        assertEquals("EDITOR",json.readTree(store.handle(3,pull).message()).path("role").asText());
        rooms.change(1,session,3,"VIEWER");
        rooms.setSharing(1,session,false);
        assertFalse(rooms.members(1,session).get(2).viaLink());
        UUID finalInvite=UUID.fromString(rooms.setSharing(1,session,true).token());
        assertEquals(3,rooms.members(1,session).size());
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.change(2,session,3,"EDITOR"));
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.change(1,session,1,"REVOKE"));
        var request=json.createObjectNode().put("session",session).put("type","submit").put("schema",3)
                .put("client",UUID.randomUUID().toString()).put("op",UUID.randomUUID().toString()).put("base",0);
        request.set("steps",json.readTree("""
                [{"stepType":"replace","from":1,"to":1,"slice":{"content":[{"type":"text","text":"协同试写"}]}}]
                """));
        assertThrows(DraftCollabStore.ReadOnly.class,()->store.handle(3,request));
        assertThrows(DraftCollabStore.Denied.class,()->store.handle(4,request));
        assertTrue(store.handle(1,request).changed());
        assertFalse(store.handle(1,request).changed());
        assertThrows(DraftCollabStore.Invalid.class,()->store.handle(1,request.deepCopy().put("base",1)));
        assertEquals(1,db.queryForObject("SELECT COUNT(*) FROM article_collab_op",Integer.class));
        try(var ctx=new AnnotationConfigServletWebServerApplicationContext(Fixture.class)){
            var browser=new ProcessBuilder("node","tests/probes/network-check.mjs").directory(Path.of("frontend").toFile()).redirectError(ProcessBuilder.Redirect.INHERIT);
            browser.environment().put("VITE_API_PROXY","http://127.0.0.1:"+ctx.getWebServer().getPort());
            browser.environment().put("TEST_ROOM",session);
            browser.environment().put("TEST_TICKETS",String.join(",",tickets));
            var p=browser.start();
            try{
                // The editor holds its next submit until the new role has committed.
                var signal=java.util.concurrent.CompletableFuture.supplyAsync(() ->
                        p.inputReader().lines().anyMatch("downgrade-editor"::equals));
                assertTrue(signal.get(60,TimeUnit.SECONDS));
                rooms.change(1,session,2,"VIEWER");
                p.getOutputStream().write(1);
                p.getOutputStream().flush();
                assertTrue(p.waitFor(70,TimeUnit.SECONDS));
                assertEquals(0,p.exitValue());
            }finally{if(p.isAlive())p.destroyForcibly();}
        }
        rooms.change(1,session,2,"REVOKE");
        assertThrows(DraftCollabStore.Denied.class,()->store.handle(2,request));
        String saved = db.queryForObject("SELECT snapshot_doc_json FROM article_collab_session",String.class);
        assertFalse(saved.contains("仅本地"));
        assertTrue(saved.contains("恢复") && saved.contains("通过"));
        assertEquals(1,saved.split("仅一次",-1).length-1);
        var reloaded = new DraftCollabStore(db,new TransactionTemplate(new DataSourceTransactionManager(ds)),
                Integer.parseInt(System.getenv("COLLAB_ENGINE_PORT")),System.getenv("COLLAB_ENGINE_SECRET"));
        var snapshot = reloaded.handle(1, request.deepCopy().put("type","pull").put("base",-1));
        assertEquals(saved, json.readTree(snapshot.message()).get("doc").asText());
        long version=json.readTree(snapshot.message()).get("head").asLong();
        String hash=DraftCollabStore.hash(saved);
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.finish(1,session,version-1,hash));
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.finish(2,session,version,hash));
        assertEquals("42",rooms.finish(1,session,version,hash));
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.join(3,session,finalInvite));
        assertThrows(DraftCollabStore.Denied.class,()->store.handle(1,request));
        var restored=json.readTree(db.queryForObject("SELECT payload FROM article_revision",String.class));
        assertTrue(restored.path("content").asText().contains("通过"));
        assertTrue(restored.path("content").asText().contains("原始内容"));
        assertEquals("原始标题",restored.path("title").asText());
        assertEquals("91",restored.path("categoryId").asText());
        assertEquals("测试",restored.path("tagNames").get(0).asText());
        assertEquals(2L,db.queryForObject("SELECT lock_version FROM article_revision",Long.class));
        assertNull(db.queryForObject("SELECT collab_session_id FROM article_revision",String.class));
        assertEquals(db.queryForObject("SELECT max(version) FROM article_collab_op",Long.class),
                db.queryForObject("SELECT head_version FROM article_collab_session",Long.class));
    }
}
