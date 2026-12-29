package com.easyjob.collab;

import com.easyjob.config.ChatHandshakeInterceptor;
import com.easyjob.exception.BusinessException;
import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import java.util.List;
import static org.junit.jupiter.api.Assertions.*;

class DraftPilotTest {
    @Test void roomEligibilityDoesNotGrantGeneralAccess() {
        String session=java.util.UUID.randomUUID().toString();
        var pilot=new DraftPilot("1","2:"+session);
        assertTrue(pilot.mayConnect(2));
        assertFalse(pilot.mayConnect(3));
        assertTrue(pilot.eligibleFor(2,session));
        assertFalse(pilot.eligibleFor(2,null));
        assertFalse(pilot.eligibleFor(2,java.util.UUID.randomUUID().toString()));
        assertFalse(pilot.eligibleFor(3,session));
        assertFalse(pilot.allowedOwners().contains(2L));
        assertThrows(BusinessException.class,()->pilot.require(2));
        assertThrows(IllegalArgumentException.class,()->new DraftPilot("1","2:*"));
    }

    @Test void disabledByDefaultWithoutDatabaseOrEngineConfiguration() {
        new ApplicationContextRunner()
                .withUserConfiguration(DraftSocketConfig.class, DraftRooms.class, DraftRoomController.class)
                .run(ctx -> {
                    assertTrue(ctx.getBeansOfType(DraftRoomController.class).isEmpty());
                    assertTrue(ctx.getBeansOfType(DraftSocket.class).isEmpty());
                    assertTrue(ctx.getBeansOfType(DraftRooms.class).isEmpty());
                });
    }

    @Test void enablingTheServiceAloneDoesNotAdmitAnyone() {
        var ds = new DriverManagerDataSource();
        var runner = new ApplicationContextRunner()
                .withPropertyValues("easyjob.collab.enabled=true", "COLLAB_ENGINE_SECRET=" + "x".repeat(32))
                .withBean(com.easyjob.service.ArticleRevisionService.class, () ->
                        org.mockito.Mockito.mock(com.easyjob.service.ArticleRevisionService.class))
                .withBean(JdbcTemplate.class, () -> new JdbcTemplate(ds))
                .withBean(DataSourceTransactionManager.class, () -> new DataSourceTransactionManager(ds))
                .withInitializer(ctx -> ctx.getBeanFactory().registerSingleton("handshake", new ChatHandshakeInterceptor()))
                .withUserConfiguration(DraftSocketConfig.class, DraftRooms.class, DraftRoomController.class);
        runner.run(ctx -> {
            var rooms = ctx.getBean(DraftRooms.class);
            assertFalse(rooms.eligible(1));
            assertThrows(BusinessException.class, () -> rooms.start(1, 42, 5, 0));
            assertThrows(BusinessException.class, () -> rooms.sharing(1, "room"));
            assertThrows(BusinessException.class, () -> rooms.change(1, "room", 2, "EDITOR"));
            assertThrows(BusinessException.class, () -> rooms.finish(1, "room", 0, "hash",false));
        });
        runner.withPropertyValues("easyjob.collab.pilot-users=1,3").run(ctx -> {
            var rooms = ctx.getBean(DraftRooms.class);
            assertTrue(rooms.eligible(1));
            assertFalse(rooms.eligible(2));
            assertTrue(rooms.eligible(3));
        });
    }

    @Test void denyByDefaultAndMatchExactIdsOnly() {
        assertFalse(new DraftPilot("").includes(1));
        assertFalse(new DraftPilot("  ").includes(1));
        var pilot = new DraftPilot(" 12, 123 ,12 ");
        assertTrue(pilot.includes(12));
        assertTrue(pilot.includes(123));
        assertFalse(pilot.includes(1));
        assertThrows(BusinessException.class, () -> pilot.require(13));
    }

    @Test void rejectMalformedLists() {
        for (String value : List.of("*", "1,*", "0", "1,", "1,,2", "-1", "9223372036854775808"))
            assertThrows(IllegalArgumentException.class, () -> new DraftPilot(value));
    }
}
