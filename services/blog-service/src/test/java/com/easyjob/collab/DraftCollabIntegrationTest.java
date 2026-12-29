package com.easyjob.collab;

import com.easyjob.security.IdentityTokens.Principal;
import com.easyjob.security.SocketCredentials;
import com.easyjob.utils.UserContext;
import com.easyjob.service.ArticleRevisionService;
import com.easyjob.mapper.ArticleRevisionMapper;
import com.easyjob.exception.BusinessException;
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
        String ddl=Files.readString(Path.of("services/python-agent/migrations/076_article_collaboration.sql"));
        for(String stmt:ddl.split(";"))if(!stmt.isBlank())db.execute(stmt);
        var json=new ObjectMapper();
        db.execute("CREATE TABLE user_info(user_id BIGINT PRIMARY KEY,status INT,nick_name VARCHAR(30))");
        db.execute("INSERT INTO user_info VALUES (1,1,'作者'),(2,1,'编辑'),(3,1,'读者'),(4,1,'未入选')");
        db.execute("CREATE TABLE article_info(article_id BIGINT PRIMARY KEY,user_id BIGINT,deleted INT)");
        db.execute("""
                CREATE TABLE article_revision(revision_id BIGINT PRIMARY KEY,article_id BIGINT UNIQUE,
                author_id BIGINT,state INT,deleted INT,is_current INT,lock_version BIGINT,payload JSON,
                content_hash CHAR(64),updated_at DATETIME(3))
                """);
        String binding=Files.readString(Path.of("services/python-agent/migrations/077_bind_collab_draft.sql"));
        for(String stmt:binding.split(";"))if(!stmt.isBlank())db.execute(stmt);
        String sharing=Files.readString(Path.of("services/python-agent/migrations/078_collab_link_access.sql"));
        for(String stmt:sharing.split(";"))if(!stmt.isBlank())db.execute(stmt);
        String checkpoints=Files.readString(Path.of("services/python-agent/migrations/079_collab_checkpoints.sql"));
        for(String stmt:checkpoints.split(";"))if(!stmt.isBlank())db.execute(stmt);
        String retention=Files.readString(Path.of("services/python-agent/migrations/080_collab_version_retention.sql"));
        for(String stmt:retention.split(";"))if(!stmt.isBlank())db.execute(stmt);
        String leases=Files.readString(Path.of("services/python-agent/migrations/081_collab_node_lease.sql"));
        for(String stmt:leases.split(";"))if(!stmt.isBlank())db.execute(stmt);
        String inbox=Files.readString(Path.of("services/python-agent/migrations/082_collab_inbox.sql"));
        for(String stmt:inbox.split(";"))if(!stmt.isBlank())db.execute(stmt);
        db.execute(Files.readString(Path.of("services/python-agent/migrations/083_collab_member_directory.sql")));
        db.execute(Files.readString(Path.of("services/python-agent/migrations/084_collab_comments.sql")));
        checkMembership(db);
        String payload=json.writeValueAsString(Map.of("title","原始标题","tagNames",List.of("测试"),
                "categoryId","91","contentType",1,"content","<p>原始内容</p>"));
        db.update("INSERT INTO article_revision VALUES (5,42,1,0,0,1,0,?,?,NOW(),NULL)",payload,DraftCollabStore.hash(payload));
        db.execute("ALTER TABLE article_revision ADD submitted_at DATETIME(3), ADD version_no INT DEFAULT 1");
        db.execute("CREATE TABLE category(category_id BIGINT PRIMARY KEY, migrated_to BIGINT, parent_id BIGINT, status INT)");
        db.execute("CREATE TABLE article_review_log(article_id BIGINT, revision_id BIGINT, actor_id BIGINT, action VARCHAR(32), reason VARCHAR(255), content_hash CHAR(64))");
        var factory=new org.mybatis.spring.SqlSessionFactoryBean();
        factory.setDataSource(ds);
        factory.setMapperLocations(new org.springframework.core.io.ClassPathResource("mapper/ArticleRevisionMapper.xml"));
        var mapper=new org.mybatis.spring.SqlSessionTemplate(factory.getObject()).getMapper(ArticleRevisionMapper.class);
        var revisions=new ArticleRevisionService(mapper,json,null,null,null,null,null,null,null);
        var manager=new DataSourceTransactionManager(ds);
        var pilot=new DraftPilot("1,2,3");
        store=new DraftCollabStore(db,new TransactionTemplate(manager),
                Integer.parseInt(System.getenv("COLLAB_ENGINE_PORT")),System.getenv("COLLAB_ENGINE_SECRET"),pilot);
        var rooms=new DraftRooms(db,manager,store,revisions);
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.start(2,42,5,0));
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.start(1,42,5,99));
        String session=rooms.start(1,42,5,0);
        assertEquals(session,rooms.start(1,42,5,0));
        assertEquals(session,rooms.documents(1,"owned","标题",1).records().getFirst().session());
        assertTrue(rooms.documents(1,"shared","",1).records().isEmpty());
        assertTrue(rooms.documents(1,"all","%",1).records().isEmpty());
        assertTrue(rooms.documents(1,"all","",2).records().isEmpty());
        assertTrue(rooms.documents(2,"all","",1).records().isEmpty());
        assertThrows(BusinessException.class,()->rooms.documents(4,"all","",1));
        assertThrows(BusinessException.class,()->rooms.documents(1,"all","",0));
        assertThrows(BusinessException.class,()->rooms.documents(1,"unknown","",1));
        db.update("UPDATE article_revision SET lock_version=lock_version+1 WHERE revision_id=5");
        assertTrue(rooms.documents(1,"owned","",1).records().isEmpty());
        db.update("UPDATE article_revision SET lock_version=lock_version-1 WHERE revision_id=5");
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.change(1,session,4,"EDITOR"));
        rooms.change(1,session,2,"EDITOR");
        String initialHash=db.queryForObject("SELECT snapshot_doc_hash FROM article_collab_session WHERE session_id=?",String.class,session);
        assertTrue(store.canAssist(1,session,0,initialHash));
        assertFalse(store.canAssist(2,session,0,initialHash));
        assertFalse(store.canAssist(1,session,1,initialHash));
        assertFalse(store.canAssist(1,session,0,"0".repeat(64)));
        var query=com.easyjob.rpc.v1.BlogQuery.newBuilder().setKind("collab_selection")
                .setName(session).addNames(initialHash).setCursor(0)
                .setIdentity(com.easyjob.rpc.v1.Identity.newBuilder().setUserId(1));
        var service=new com.easyjob.agent.service.AgentBlogQueryService(null,java.util.Optional.of(store));
        assertEquals(java.util.Map.of("allowed",true),service.read(query.build()));
        assertEquals(java.util.Map.of("allowed",false),new com.easyjob.agent.service.AgentBlogQueryService(null).read(query.build()));
        assertEquals(java.util.Map.of("allowed",false),service.read(query.setIdentity(
                com.easyjob.rpc.v1.Identity.newBuilder().setUserId(2)).build()));
        assertNull(rooms.sharing(1,session).token());
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.sharing(2,session));
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.setSharing(2,session,true));
        var mvc=MockMvcBuilders.standaloneSetup(new DraftRoomController(rooms,new DraftSocket(store))).build();
        String api="/api/collab/"+session;
        UUID invite;
        try {
            UserContext.setUserId(1L);
            mvc.perform(get("/api/collab/access")).andExpect(header().string("Cache-Control","no-store"))
                    .andExpect(jsonPath("$.data").value(true));
            UserContext.setUserId(4L);
            mvc.perform(get("/api/collab/access")).andExpect(jsonPath("$.data").value(false));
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
            mvc.perform(get("/api/collab/documents").param("scope","shared").param("userId","1"))
                    .andExpect(header().string("Cache-Control","no-store"))
                    .andExpect(jsonPath("$.data.records.length()").value(1))
                    .andExpect(jsonPath("$.data.records[0].title").value("原始标题"))
                    .andExpect(jsonPath("$.data.records[0].ownerName").value("作者"))
                    .andExpect(jsonPath("$.data.records[0].role").value("VIEWER"))
                    .andExpect(jsonPath("$.data.records[0].session").value(session))
                    .andExpect(jsonPath("$.data.records[0].token").doesNotExist())
                    .andExpect(jsonPath("$.data.records[0].content").doesNotExist())
                    .andExpect(jsonPath("$.data.hasMore").value(false));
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
        // Reopening the same data with a smaller pilot must supersede old memberships.
        var reduced=new DraftCollabStore(db,new TransactionTemplate(manager),
                Integer.parseInt(System.getenv("COLLAB_ENGINE_PORT")),System.getenv("COLLAB_ENGINE_SECRET"),new DraftPilot("1,3"));
        assertThrows(DraftCollabStore.Denied.class,()->reduced.handle(2,pull));
        assertThrows(DraftCollabStore.Denied.class,()->reduced.participants(session,2));
        assertEquals(2,reduced.participants(session,1).size());
        var noOwner=new DraftCollabStore(db,new TransactionTemplate(manager),
                Integer.parseInt(System.getenv("COLLAB_ENGINE_PORT")),System.getenv("COLLAB_ENGINE_SECRET"),new DraftPilot("2,3"));
        assertThrows(DraftCollabStore.Denied.class,()->noOwner.handle(2,pull));
        assertTrue(new DraftRooms(db,manager,noOwner,revisions).documents(2,"all","",1).records().isEmpty());
        assertEquals("EDITOR",rooms.documents(2,"shared","",1).records().getFirst().role());
        assertThrows(com.easyjob.exception.BusinessException.class,()->new DraftRooms(db,manager,noOwner,revisions).join(3,session,invite));
        rooms.setSharing(1,session,false);
        assertTrue(rooms.documents(3,"all","",1).records().isEmpty());
        assertThrows(DraftCollabStore.Denied.class,()->store.handle(3,pull));
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.join(3,session,invite));
        UUID nextInvite=UUID.fromString(rooms.setSharing(1,session,true).token());
        assertNotEquals(invite,nextInvite);
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.join(3,session,invite));
        rooms.join(3,session,nextInvite);
        rooms.change(1,session,3,"REVOKE");
        assertTrue(rooms.documents(3,"all","",1).records().isEmpty());
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.join(3,session,nextInvite));
        rooms.setSharing(1,session,false);
        assertTrue(rooms.documents(3,"all","",1).records().isEmpty());
        UUID lastInvite=UUID.fromString(rooms.setSharing(1,session,true).token());
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.join(3,session,lastInvite));
        rooms.change(1,session,3,"EDITOR");
        rooms.join(3,session,lastInvite);
        assertEquals("EDITOR",json.readTree(store.handle(3,pull).message()).path("role").asText());
        rooms.change(1,session,3,"VIEWER");
        rooms.setSharing(1,session,false);
        assertEquals("VIEWER",rooms.documents(3,"shared","",1).records().getFirst().role());
        assertFalse(rooms.members(1,session).get(2).viaLink());
        UUID finalInvite=UUID.fromString(rooms.setSharing(1,session,true).token());
        assertEquals(3,rooms.members(1,session).size());
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.change(2,session,3,"EDITOR"));
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.change(1,session,1,"REVOKE"));
        var thread=UUID.randomUUID();
        var range=new DraftComments.Selection(0,initialHash,1,3,"原始");
        var note=new DraftComments.Post(thread,null,"核对这段",2L,range);
        var comments=rooms.comments;
        assertThrows(BusinessException.class,()->comments.post(session,3,note));
        assertThrows(BusinessException.class,()->comments.post(session,1,new DraftComments.Post(thread,null,"错误",4L,range)));
        assertThrows(BusinessException.class,()->comments.post(session,1,new DraftComments.Post(thread,null,"错误",2L,
                new DraftComments.Selection(0,initialHash,1,3,"伪造"))));
        comments.post(session,1,note);
        var reply=new DraftComments.Post(UUID.randomUUID(),thread,"已核对",1L,null);
        comments.post(session,2,reply);
        var board=comments.list(session,3);
        assertEquals(2,board.entries().size());
        var marks=comments.list(session,3,true);
        assertEquals(board.anchors(),marks.anchors());
        assertTrue(marks.entries().isEmpty() && marks.members().isEmpty());
        assertThrows(BusinessException.class,()->comments.list(session,4,true));
        assertEquals("编辑",board.entries().stream().filter(e->e.parent()==null).findFirst().orElseThrow().mentionName());
        assertThrows(BusinessException.class,()->comments.resolve(session,2,thread,true));
        comments.resolve(session,1,thread,true);
        assertTrue(comments.list(session,3,true).anchors().isEmpty());
        assertThrows(BusinessException.class,()->comments.post(session,2,new DraftComments.Post(UUID.randomUUID(),thread,"迟到",null,null)));
        comments.resolve(session,1,thread,false);
        assertThrows(BusinessException.class,()->comments.list(session,4));
        var request=json.createObjectNode().put("session",session).put("type","submit").put("schema",3)
                .put("client",UUID.randomUUID().toString()).put("op",UUID.randomUUID().toString()).put("base",0);
        request.set("steps",json.readTree("""
                [{"stepType":"replace","from":1,"to":1,"slice":{"content":[{"type":"text","text":"协同试写"}]}}]
                """));
        assertThrows(DraftCollabStore.ReadOnly.class,()->store.handle(3,request));
        assertThrows(DraftCollabStore.Denied.class,()->store.handle(4,request));
        var scopedStore=new DraftCollabStore(db,new TransactionTemplate(manager),
                Integer.parseInt(System.getenv("COLLAB_ENGINE_PORT")),System.getenv("COLLAB_ENGINE_SECRET"),
                new DraftPilot("1,2,3","4:"+session));
        var scoped=new DraftRooms(db,manager,scopedStore,revisions);
        assertFalse(scoped.eligible(4,session));
        assertThrows(BusinessException.class,()->scoped.join(4,session,finalInvite));
        assertThrows(DraftCollabStore.Denied.class,()->scopedStore.handle(4,pull));
        scoped.change(1,session,4,"EDITOR");
        assertThrows(BusinessException.class,()->scoped.join(4,session,invite));
        var guestHttp=MockMvcBuilders.standaloneSetup(new DraftRoomController(scoped,new DraftSocket(scopedStore))).build();
        try {
            UserContext.setUserId(4L);
            guestHttp.perform(get("/api/collab/access").param("session",session))
                    .andExpect(jsonPath("$.data").value(true));
            guestHttp.perform(get("/api/collab/access")).andExpect(jsonPath("$.data").value(false));
            guestHttp.perform(post(api+"/join").contentType("application/json")
                    .content(json.writeValueAsBytes(Map.of("token",finalInvite))))
                    .andExpect(jsonPath("$.code").value(200));
        } finally { UserContext.clear(); }
        assertTrue(scoped.members(1,session).stream().anyMatch(member->member.userId().equals("4")
                && member.role().equals("EDITOR") && !member.viaLink()));
        assertTrue(scoped.eligible(4,session));
        assertFalse(scoped.eligible(4,null));
        assertFalse(scoped.eligible(4,UUID.randomUUID().toString()));
        assertThrows(BusinessException.class,()->scoped.documents(4,"all","",1));
        assertThrows(BusinessException.class,()->scoped.sharing(4,session));
        assertEquals(Map.of("title","原始标题"),scoped.settings(4,session));
        assertEquals("EDITOR",json.readTree(scopedStore.handle(4,pull).message()).path("role").asText());
        assertThrows(DraftCollabStore.Denied.class,()->store.handle(4,pull));
        scoped.change(1,session,4,"VIEWER");
        scoped.join(4,session,finalInvite);
        assertThrows(DraftCollabStore.ReadOnly.class,()->scopedStore.handle(4,request));
        scoped.change(1,session,4,"REVOKE");
        assertThrows(BusinessException.class,()->scoped.join(4,session,finalInvite));
        assertFalse(scoped.eligible(4,session));
        assertThrows(DraftCollabStore.Denied.class,()->scopedStore.handle(4,request));
        assertTrue(store.handle(1,request).changed());
        assertFalse(store.handle(1,request).changed());
        assertThrows(DraftCollabStore.Invalid.class,()->store.handle(1,request.deepCopy().put("base",1)));
        assertEquals(1,db.queryForObject("SELECT COUNT(*) FROM article_collab_op",Integer.class));
        assertEquals(new DraftComments.Anchor(thread.toString(),1,5,7),comments.list(session,2).anchors().getFirst());
        assertEquals(5,comments.list(session,1).anchors().getFirst().from());
        assertThrows(BusinessException.class,()->comments.post(session,1,new DraftComments.Post(UUID.randomUUID(),null,"已过期",null,range)));
        assertEquals(initialHash,db.queryForObject("SELECT snapshot_doc_hash FROM article_collab_session",String.class));
        assertThrows(BusinessException.class,()->rooms.save(2,session,0,initialHash,"越权"));
        assertThrows(BusinessException.class,()->rooms.save(1,session,0,initialHash,"落后版本"));
        assertThrows(BusinessException.class,()->rooms.versions(2,session,null));
        assertThrows(BusinessException.class,()->rooms.preview(2,session,0));
        assertThrows(BusinessException.class,()->rooms.restore(2,session,0,1,initialHash));
        String latest=db.queryForObject("SELECT head_doc_hash FROM article_collab_session",String.class);
        assertNotEquals(initialHash,latest);
        assertTrue(store.canAssist(1,session,1,latest));
        assertFalse(store.canAssist(1,session,1,initialHash));
        var cold=new DraftCollabStore(db,new TransactionTemplate(manager),
                Integer.parseInt(System.getenv("COLLAB_ENGINE_PORT")),System.getenv("COLLAB_ENGINE_SECRET"),pilot);
        var full=request.deepCopy().put("type","pull").put("base",-1);
        db.update("UPDATE article_collab_op SET doc_hash=REPEAT('0',64)");
        assertThrows(DraftCollabStore.Invalid.class,()->cold.handle(1,full));
        var coldRooms=new DraftRooms(db,manager,cold,revisions);
        var broken=assertThrows(BusinessException.class,()->coldRooms.save(1,session,1,latest,"校验失败"));
        assertEquals(500,broken.getCode());
        assertTrue(broken.getMessage().contains("校验失败"));
        assertTrue(rooms.versions(1,session,null).isEmpty());
        db.update("UPDATE article_collab_op SET doc_hash=?",latest);
        // Force the exact read interleaving of an older head and a newer checkpoint.
        db.update("UPDATE article_collab_session SET snapshot_batch_seq=2 WHERE session_id=?",session);
        var http=MockMvcBuilders.standaloneSetup(new DraftRoomController(coldRooms,new DraftSocket(cold)))
                .setControllerAdvice(new com.easyjob.config.GlobalExceptionHandler("1MB","10MB")).build();
        try {
            UserContext.setUserId(1L);
            db.update("""
                    INSERT INTO article_collab_version(session_id,version,saved_by,title,doc_json,doc_hash)
                    SELECT session_id,0,1,'初始',snapshot_doc_json,snapshot_doc_hash FROM article_collab_session
                    WHERE session_id=?
                    """,session);
            for(String path:List.of("/versions","/versions/0/restore","/finish","/submit")) {
                http.perform(post(api+path).contentType("application/json")
                        .content(json.writeValueAsBytes(Map.of("version",1,"hash",latest,"title","重试"))))
                        .andExpect(status().isOk()).andExpect(jsonPath("$.code").value(409))
                        .andExpect(jsonPath("$.message").value("草稿或协同版本已变化，请刷新后重试"));
            }
            assertEquals(1,rooms.versions(1,session,null).size());
        } finally {
            UserContext.clear();
            db.update("UPDATE article_collab_session SET snapshot_batch_seq=0 WHERE session_id=?",session);
        }
        assertEquals(store.handle(1,full).message(),cold.handle(1,full).message());
        cold.flushCheckpoints();
        assertEquals(new DraftComments.Anchor(thread.toString(),1,5,7),comments.list(session,2).anchors().getFirst());
        assertEquals(5,comments.list(session,1).anchors().getFirst().from());
        assertThrows(BusinessException.class,()->comments.post(session,1,new DraftComments.Post(UUID.randomUUID(),null,"已过期",null,range)));
        assertEquals(initialHash,db.queryForObject("SELECT snapshot_doc_hash FROM article_collab_session",String.class));
        db.update("UPDATE article_collab_session SET snapshot_due_at=CURRENT_TIMESTAMP(3)");
        cold.flushCheckpoints();
        assertEquals(latest,db.queryForObject("SELECT snapshot_doc_hash FROM article_collab_session",String.class));
        assertNull(db.queryForObject("SELECT snapshot_due_at FROM article_collab_session",String.class));
        try(var ctx=new AnnotationConfigServletWebServerApplicationContext(Fixture.class)){
            var browser=new ProcessBuilder("node","tests/probes/network-check.mjs").directory(Path.of("frontend").toFile()).redirectError(ProcessBuilder.Redirect.INHERIT);
            browser.environment().put("VITE_API_PROXY","http://127.0.0.1:"+ctx.getWebServer().getPort());
            browser.environment().put("TEST_ROOM",session);
            browser.environment().put("TEST_TICKETS",String.join(",",tickets));
            var p=browser.start();
            try{
                var signals=new java.util.concurrent.LinkedBlockingQueue<String>();
                java.util.concurrent.CompletableFuture.runAsync(()->p.inputReader().lines().forEach(signals::add));
                // This initial signal includes starting Vite and opening four browser contexts.
                assertEquals("drain-pending",signals.poll(120,TimeUnit.SECONDS));
                var firstHead=json.readTree(store.handle(1,pull).message());
                var moved=assertThrows(BusinessException.class,()->rooms.finish(1,session,
                        firstHead.get("head").asLong(),firstHead.get("hash").asText(),true));
                assertEquals(409,moved.getCode());
                assertTrue(moved.getMessage().contains("更新"),moved.getMessage());
                assertEquals("downgrade-editor",signals.poll(15,TimeUnit.SECONDS));
                rooms.change(1,session,2,"VIEWER");
                p.getOutputStream().write(1);
                p.getOutputStream().flush();
                assertEquals("finish-room",signals.poll(15,TimeUnit.SECONDS));
                rooms.change(1,session,2,"REVOKE");
                assertThrows(BusinessException.class,()->comments.list(session,2));
                assertThrows(DraftCollabStore.Denied.class,()->store.handle(2,request));
                String saved = json.readTree(store.handle(1,full).message()).required("doc").asText();
                assertFalse(saved.contains("仅本地"));
                assertTrue(saved.contains("恢复") && saved.contains("通过"));
                assertEquals(1,saved.split("仅一次",-1).length-1);
                var reloaded = new DraftCollabStore(db,new TransactionTemplate(new DataSourceTransactionManager(ds)),
                        Integer.parseInt(System.getenv("COLLAB_ENGINE_PORT")),System.getenv("COLLAB_ENGINE_SECRET"),pilot);
                var snapshot = reloaded.handle(1, request.deepCopy().put("type","pull").put("base",-1));
                assertEquals(saved, json.readTree(snapshot.message()).get("doc").asText());
                long version=json.readTree(snapshot.message()).get("head").asLong();
                String hash=DraftCollabStore.hash(saved);
                assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.finish(1,session,version-1,hash,false));
                assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.finish(2,session,version,hash,false));
                assertEquals("42",rooms.finish(1,session,version,hash,false));
                assertThrows(BusinessException.class,()->comments.list(session,1));
                assertTrue(rooms.documents(1,"all","",1).records().isEmpty());
                assertEquals(saved,db.queryForObject("SELECT snapshot_doc_json FROM article_collab_session",String.class));
                assertTrue(p.waitFor(70,TimeUnit.SECONDS));
                assertEquals(0,p.exitValue());
            }finally{if(p.isAlive())p.destroyForcibly();}
        }
        assertThrows(com.easyjob.exception.BusinessException.class,()->rooms.join(3,session,finalInvite));
        assertFalse(store.canAssist(1,session,0,initialHash));
        assertThrows(DraftCollabStore.Denied.class,()->store.handle(1,request));
        var restored=json.readTree(db.queryForObject("SELECT payload FROM article_revision",String.class));
        assertTrue(restored.path("content").asText().contains("通过"));
        assertFalse(restored.toString().contains("核对这段"));
        assertTrue(restored.path("content").asText().contains("原始内容"));
        assertTrue(restored.path("content").asText().contains("<strong>协作加粗</strong>"));
        assertEquals("原始标题",restored.path("title").asText());
        assertEquals("91",restored.path("categoryId").asText());
        assertEquals("测试",restored.path("tagNames").get(0).asText());
        assertEquals(2L,db.queryForObject("SELECT lock_version FROM article_revision",Long.class));
        assertNull(db.queryForObject("SELECT collab_session_id FROM article_revision",String.class));
        assertEquals(db.queryForObject("SELECT max(version) FROM article_collab_op",Long.class),
                db.queryForObject("SELECT head_version FROM article_collab_session",Long.class));

        // Submit the same draft from a fresh room using the actual MyBatis review pipeline.
        String review=rooms.start(1,42,5,2);
        String link=rooms.setSharing(1,review,true).token();
        String digest=db.queryForObject("SELECT snapshot_doc_hash FROM article_collab_session WHERE session_id=?",String.class,review);
        assertThrows(BusinessException.class,()->rooms.finish(1,review,0,digest,true)); // offline owner
        var events=new ArrayList<String>();
        store.drain.attach("reviewer-tab",new DraftDrain.Tab(review,1,body->{
            var event=json.readTree(body);
            events.add(event.path("type").asText());
            if ("drain".equals(events.getLast())) store.drain.acknowledge(review,"reviewer-tab",json.createObjectNode()
                    .put("nonce",event.path("nonce").asText()).put("ok",true).put("version",0).put("hash",digest));
        }));
        var invalid=assertThrows(BusinessException.class,()->rooms.finish(1,review,0,digest,true));
        assertTrue(invalid.getMessage().contains("分类"),invalid.getMessage());
        assertEquals(List.of("drain","resume"),events);
        assertEquals(link,rooms.sharing(1,review).token());
        assertEquals(review,db.queryForObject("SELECT collab_session_id FROM article_revision",String.class));
        assertEquals(3L,db.queryForObject("SELECT lock_version FROM article_revision",Long.class));
        assertEquals(0,db.queryForObject("SELECT COUNT(*) FROM article_review_log",Integer.class));
        db.update("INSERT INTO category VALUES (91,NULL,0,1)");
        rooms.change(1,review,2,"VIEWER");
        assertFalse(rooms.settings(1,review).containsKey("content"));
        assertEquals(Map.of("title","原始标题"),rooms.settings(2,review));
        var settings=new com.easyjob.dto.ArticleCreateDTO();
        settings.setExpectedRevisionId("5");
        settings.setExpectedLockVersion(3L);
        settings.setTitle("新的文章标题");
        settings.setCategoryId("91");
        settings.setContent("绝不能整体覆盖");
        assertThrows(BusinessException.class,()->rooms.saveSettings(2,review,settings));
        assertEquals(4L,rooms.saveSettings(1,review,settings));
        assertThrows(BusinessException.class,()->rooms.finish(1,review,0,digest,true,3L));
        assertThrows(BusinessException.class,()->rooms.saveSettings(1,review,settings));
        assertEquals(Map.of("title","新的文章标题"),rooms.settings(2,review));
        assertEquals(restored.get("content"),json.readTree(db.queryForObject("SELECT payload FROM article_revision",String.class)).get("content"));
        rooms.change(1,review,2,"REVOKE");
        assertThrows(BusinessException.class,()->rooms.settings(2,review));
        try {
            UserContext.setUserId(1L);
            mvc.perform(post("/api/collab/"+review+"/submit").contentType("application/json")
                    .content(json.writeValueAsBytes(Map.of("version",0,"hash",digest))))
                    .andExpect(jsonPath("$.data.articleId").value("42"));
        } finally { UserContext.clear(); }
        assertEquals(List.of("drain","resume","drain","closed"),events);
        assertThrows(BusinessException.class,()->rooms.finish(1,review,0,digest,true));
        assertEquals(1,db.queryForObject("SELECT state FROM article_revision",Integer.class));
        assertEquals(1,db.queryForObject("SELECT COUNT(*) FROM article_review_log WHERE action='submit'",Integer.class));
        assertNull(db.queryForObject("SELECT collab_session_id FROM article_revision",String.class));
        assertEquals(0,db.queryForObject("SELECT COUNT(*) FROM article_info",Integer.class));
        assertEquals(restored.path("content"),json.readTree(db.queryForObject("SELECT payload FROM article_revision",String.class)).path("content"));

        // A step version and a submitted batch are different units. Simulate an existing
        // pre-079 checkpoint at a nonzero version and a process restart after 99 batches.
        String testId=UUID.randomUUID().toString();
        String seed=json.readTree(snapshotFor(db,review)).toString();
        db.update("""
                INSERT INTO article_collab_session(session_id,owner_id,schema_version,head_version,batch_seq,
                  snapshot_doc_json,snapshot_doc_hash) VALUES(?,1,3,12,6,?,?)
                """,testId,seed,DraftCollabStore.hash(seed));
        db.update("INSERT INTO article_collab_member(session_id,user_id,member_role) VALUES(?,1,'OWNER')",testId);
        var multi=request.deepCopy().put("session",testId);
        var pair=json.createArrayNode().add(request.get("steps").get(0)).add(request.get("steps").get(0));
        multi.set("steps",pair);
        String dueSql="SELECT snapshot_due_at FROM article_collab_session WHERE session_id=?";
        String firstDue=null;
        for(int i=0;i<99;i++) {
            multi.put("base",12+2*i).put("op",UUID.randomUUID().toString());
            assertTrue(store.handle(1,multi).changed());
            if (i==0) {
                var at14=new DraftComments.Selection(14,store.head(testId,1,false).hash(),1,3,"协同");
                comments.post(testId,1,new DraftComments.Post(UUID.randomUUID(),null,"跨检查点",null,at14));
                firstDue=db.queryForObject(dueSql,String.class,testId);
                assertNotNull(firstDue);
                long remaining=db.queryForObject("""
                        SELECT TIMESTAMPDIFF(MICROSECOND,CURRENT_TIMESTAMP(3),snapshot_due_at)
                        FROM article_collab_session WHERE session_id=?
                        """,Long.class,testId);
                assertTrue(remaining>25_000_000 && remaining<=30_000_000);
            }
        }
        assertEquals(firstDue,db.queryForObject(dueSql,String.class,testId));
        var rewind=full.deepCopy().put("session",testId).put("base",12);
        assertFalse(json.readTree(store.handle(1,rewind).message()).has("following"));
        var first=json.readTree(store.handle(1,rewind.put("catchUp",true)).message());
        assertEquals(14,first.path("version").asInt());
        assertEquals(7,first.required("following").size());
        // A stale submission can catch up without submitting once per missed batch.
        var stale=multi.deepCopy().put("base",12).put("op",UUID.randomUUID().toString());
        assertFalse(json.readTree(store.handle(1,stale).message()).has("following"));
        var tail=store.handle(1,stale.put("catchUp",true));
        assertFalse(tail.changed());
        assertEquals(first,json.readTree(tail.message()));
        assertThrows(DraftCollabStore.Invalid.class,()->store.handle(1,stale.deepCopy().put("op",multi.path("op").asText())));
        // A cache hit can never grant access to a user without a membership.
        assertThrows(DraftCollabStore.Denied.class,()->store.handle(2,rewind));
        int boundary=14;
        for(var next:first.required("following")) {
            assertEquals(boundary,next.required("base").asInt());
            boundary+=2;
            assertEquals(boundary,next.required("version").asInt());
        }
        assertThrows(DraftCollabStore.Invalid.class,()->store.handle(1,rewind.put("base",13)));
        assertEquals(seed,snapshotFor(db,testId));
        assertEquals(6L,db.queryForObject("SELECT snapshot_batch_seq FROM article_collab_session WHERE session_id=?",Long.class,testId));
        var restarted=new DraftCollabStore(db,new TransactionTemplate(manager),
                Integer.parseInt(System.getenv("COLLAB_ENGINE_PORT")),System.getenv("COLLAB_ENGINE_SECRET"),pilot);
        var fetch=full.deepCopy().put("session",testId);
        assertEquals(store.handle(1,fetch).message(),restarted.handle(1,fetch).message());
        assertTrue(restarted.handle(1,multi.put("base",210).put("op",UUID.randomUUID().toString())).changed());
        assertEquals(106L,db.queryForObject("SELECT snapshot_batch_seq FROM article_collab_session WHERE session_id=?",Long.class,testId));
        assertEquals(212L,db.queryForObject("SELECT snapshot_version FROM article_collab_session WHERE session_id=?",Long.class,testId));
        assertNull(db.queryForObject("SELECT snapshot_due_at FROM article_collab_session WHERE session_id=?",String.class,testId));
        assertEquals(json.readTree(restarted.handle(1,fetch).message()).required("doc").asText(),snapshotFor(db,testId));

        // Fill the named quota, including a misleading name, then restore with a full backup pool.
        db.update("UPDATE article_collab_session SET article_id=600,revision_id=601,revision_lock_version=1 WHERE session_id=?",testId);
        db.update("""
                INSERT INTO article_collab_version(session_id,version,saved_by,title,doc_json,doc_hash,automatic)
                WITH RECURSIVE n AS (SELECT 1 AS v UNION ALL SELECT v+1 FROM n WHERE v<120)
                SELECT ?,v,1,'恢复前自动保留',?,?,v>100 FROM n
                """,testId,seed,DraftCollabStore.hash(seed));
        String digest212=DraftCollabStore.hash(snapshotFor(db,testId));
        var limit=assertThrows(BusinessException.class,()->rooms.save(1,testId,212,digest212,"超过限额"));
        assertEquals(409,limit.getCode());
        store.drain.attach("retention-tab",new DraftDrain.Tab(testId,1,body->{
            var event=json.readTree(body);
            if ("drain".equals(event.path("type").asText())) store.drain.acknowledge(testId,"retention-tab",
                    ((com.fasterxml.jackson.databind.node.ObjectNode)event).put("ok",true).put("version",212).put("hash",digest212));
        }));
        var at212=comments.list(testId,1).anchors().getFirst();
        assertEquals(1+198*4,at212.from());
        assertEquals(212,at212.version());
        rooms.restore(1,testId,1,212,digest212);
        assertEquals(-1,comments.list(testId,1).anchors().getFirst().from());
        assertEquals(100,db.queryForObject("SELECT COUNT(*) FROM article_collab_version WHERE session_id=? AND automatic=FALSE",Integer.class,testId));
        assertEquals(20,db.queryForObject("SELECT COUNT(*) FROM article_collab_version WHERE session_id=? AND automatic=TRUE",Integer.class,testId));
        assertEquals(102,db.queryForObject("SELECT MIN(version) FROM article_collab_version WHERE session_id=? AND automatic=TRUE",Integer.class,testId));
        assertEquals(digest212,DraftCollabStore.hash(rooms.preview(1,testId,212)));

        // Preload tickets before starting the processor. Revoking a writer here
        // must exclude their ticket even though it passed admission.
        String queued=UUID.randomUUID().toString();
        db.update("""
                INSERT INTO article_collab_session(session_id,owner_id,schema_version,snapshot_doc_json,snapshot_doc_hash)
                VALUES(?,1,3,?,?)
                """,queued,seed,DraftCollabStore.hash(seed));
        db.update("INSERT INTO article_collab_member(session_id,user_id,member_role) VALUES(?,1,'OWNER'),(?,2,'EDITOR')",
                queued,queued);
        var registration=new DraftMembership(db,"test",ignored->{});
        registration.heartbeat();
        String processor=registration.current();
        try (var queue=new DraftQueue(db,store,registration,(room,version)->{});
             var users=java.util.concurrent.Executors.newVirtualThreadPerTaskExecutor()) {
            store.queue=queue;
            var submits=new ArrayList<java.util.concurrent.Future<DraftCollabStore.Result>>();
            var requests=new ArrayList<com.fasterxml.jackson.databind.node.ObjectNode>();
            for (int i=0;i<13;i++) {
                long who=i==0?2:1;
                var incoming=request.deepCopy().put("session",queued).put("op",UUID.randomUUID().toString())
                        .put("client",UUID.randomUUID().toString()).put("ordered",true)
                        .put("catchUp",true).put("wideTail",true);
                requests.add(incoming);
                submits.add(users.submit(()->store.handle(who,incoming,null,processor)));
            }
            long until=System.nanoTime()+TimeUnit.SECONDS.toNanos(4);
            while (db.queryForObject("SELECT COUNT(*) FROM article_collab_inbox",Integer.class)!=13) {
                assertTrue(System.nanoTime()<until);
                Thread.sleep(10);
            }
            db.update("UPDATE article_collab_member SET revoked_at=NOW() WHERE session_id=? AND user_id=2",queued);
            queue.start();
            var denied=assertThrows(java.util.concurrent.ExecutionException.class,()->submits.getFirst().get());
            assertInstanceOf(DraftCollabStore.Denied.class,denied.getCause());
            for(int i=1;i<13;i++) {
                assertEquals(11,json.readTree(submits.get(i).get().message()).required("following").size());
                // Retry the original, unmapped request, including those whose position changed.
                assertFalse(store.handle(1,requests.get(i)).changed());
            }
            assertThrows(DraftCollabStore.Invalid.class,()->store.handle(1,requests.get(1).deepCopy().put("base",1)));
            assertEquals(0,db.queryForObject("SELECT COUNT(*) FROM article_collab_inbox WHERE session_id=?",
                    Integer.class,queued));
            assertEquals(11,db.queryForObject("SELECT COUNT(*) FROM article_collab_op WHERE session_id=? AND request_hash<>submitted_hash",
                    Integer.class,queued));
            var start=full.deepCopy().put("session",queued).put("base",0).put("catchUp",true);
            assertEquals(7,json.readTree(store.handle(1,start).message()).required("following").size());
            assertEquals(12,json.readTree(new DraftDocuments(db,store).load(queued,12,12,
                    db.queryForObject("SELECT head_doc_hash FROM article_collab_session WHERE session_id=?",String.class,queued)))
                    .toString().split("协同试写",-1).length - seed.split("协同试写",-1).length);
        } finally {
            registration.retire();
            store.queue=null;
        }

        // A valid membership alone must not extend guest scope to a second document.
        db.update("INSERT INTO article_collab_member(session_id,user_id,member_role) VALUES(?,4,'EDITOR')",queued);
        var guestEdit=request.deepCopy().put("session",queued).put("base",12).put("op",UUID.randomUUID().toString());
        assertThrows(DraftCollabStore.Denied.class,()->scopedStore.handle(4,guestEdit));
        var otherGuestStore=new DraftCollabStore(db,new TransactionTemplate(manager),
                Integer.parseInt(System.getenv("COLLAB_ENGINE_PORT")),System.getenv("COLLAB_ENGINE_SECRET"),
                new DraftPilot("1,2,3","4:"+queued));
        assertTrue(otherGuestStore.handle(4,guestEdit).changed());
        assertEquals(13,store.head(queued,1,false).version());
        assertEquals(4L,db.queryForObject("SELECT user_id FROM article_collab_op WHERE session_id=? AND version=13",Long.class,queued));
    }

    private static void checkMembership(JdbcTemplate db) {
        var retired=new ArrayList<String>();
        var first=new DraftMembership(db,"blog",retired::add);
        var second=new DraftMembership(db,"blog",retired::add);
        assertThrows(DraftDrain.Busy.class,first::current);
        first.heartbeat();
        String old=first.current();
        first.heartbeat();
        assertEquals(old,first.current());
        second.heartbeat();
        assertNotEquals(old,second.current());
        assertEquals(Set.of(old,second.current()),first.roster(false));
        // A stalled processor loses its queue role before its socket lease.
        db.update("UPDATE article_collab_node SET expires_at=TIMESTAMPADD(SECOND,9,UTC_TIMESTAMP(3)) WHERE instance_id=?",old);
        for (boolean lock:List.of(true,false)) {
            var processors=first.processors(lock);
            assertEquals(Set.of(old,second.current()),processors.live());
            assertEquals(Set.of(second.current()),processors.eligible());
            assertEquals(second.current(),DraftQueue.leader("doc",processors.eligible()));
        }
        first.heartbeat();
        assertEquals(Set.of(old,second.current()),second.processors(false).eligible());
        first.checkWrite(old);
        assertThrows(DraftDrain.Busy.class,()->second.checkWrite(old));
        db.update("UPDATE article_collab_node SET expires_at=UTC_TIMESTAMP(3) WHERE instance_id=?",old);
        assertThrows(DraftDrain.Busy.class,()->first.checkWrite(old));
        assertEquals(Set.of(second.current()),second.roster(true));
        first.heartbeat();
        assertEquals(List.of(old),retired);
        assertNotEquals(old,first.current());
        assertThrows(DraftDrain.Busy.class,()->first.checkWrite(old));
        first.checkWrite(first.current());
        second.retire();
        assertEquals(Set.of(first.current()),first.roster(false));
        first.retire();
        assertThrows(DraftDrain.Busy.class,first::current);
        assertTrue(first.roster(false).isEmpty());
    }

    private static String snapshotFor(JdbcTemplate db,String id) {
        return db.queryForObject("SELECT snapshot_doc_json FROM article_collab_session WHERE session_id=?",String.class,id);
    }
}
