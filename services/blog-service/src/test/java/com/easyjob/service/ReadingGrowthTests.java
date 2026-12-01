package com.easyjob.service;
import com.easyjob.mapper.ReadingGrowthMapper;
import org.junit.jupiter.api.Test;
import java.sql.Timestamp;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import java.util.List;
import java.util.Map;

class ReadingGrowthTests {
    final List<Map<String,Object>> rules=List.of(Map.of("level",0,"minSeconds",0L),Map.of("level",1,"minSeconds",3600L),Map.of("level",2,"minSeconds",18000L));
    @Test void thresholdsAreInclusiveAndNeverDowngradeEarnedLevels() {
        assertEquals(0,ReadingGrowthService.levelFor(3599,0,rules));
        assertEquals(1,ReadingGrowthService.levelFor(3600,0,rules));
        assertEquals(2,ReadingGrowthService.levelFor(18000,0,rules));
        assertEquals(2,ReadingGrowthService.levelFor(0,2,rules));
        List<Map<String, Object>> higher=List.<Map<String,Object>>of(Map.of("level",0,"minSeconds",0L),Map.of("level",1,"minSeconds",7200L));
        assertEquals(1,ReadingGrowthService.levelFor(3600,1,higher));
    }
    @Test void onlyServerElapsedActiveIntervalsAreCredited() {
        Instant t=Instant.parse("2026-10-05T00:00:00Z");
        assertEquals(15042,ReadingGrowthService.creditMillis(t,t.plusMillis(15042),true));
        assertEquals(0,ReadingGrowthService.creditMillis(t,t.plusSeconds(15),false));
        assertEquals(0,ReadingGrowthService.creditMillis(t,t.minusSeconds(1),true));
        assertEquals(30000,ReadingGrowthService.creditMillis(t,t.plusSeconds(40),true));
        assertEquals(0,ReadingGrowthService.creditMillis(t,t.plusSeconds(46),true));
    }

    @Test void heartbeatAndItsReplayUseTheDayTheReadingWasRecorded() {
        ReadingGrowthMapper store = mock(ReadingGrowthMapper.class);
        String sessionId = "11111111-1111-1111-1111-111111111111";
        Instant lastBeat = Instant.parse("2026-11-24T15:59:59Z");
        LocalDate readDay = LocalDate.of(2026, 11, 24);
        when(store.lockProgress(7L)).thenReturn(Map.of("active_session", sessionId, "total_millis", 0L, "earned_level", 0));
        when(store.findSession(sessionId, 7L)).thenReturn(
                List.of(Map.of("article_id", 42L, "last_sequence", 0L, "last_heartbeat", Timestamp.from(lastBeat.minusSeconds(15)), "active", true)),
                List.of(Map.of("article_id", 42L, "last_sequence", 1L, "last_heartbeat", Timestamp.from(lastBeat), "active", true)));
        when(store.findReadableArticle(42L)).thenReturn(List.of(Map.of("status", 1, "deleted", 0, "user_id", 8L, "required_level", 0)));
        when(store.findRules()).thenReturn(rules);

        var first = new ReadingGrowthService(store, Clock.fixed(lastBeat, ZoneOffset.UTC)).heartbeat(7L, sessionId, 1, true);
        assertEquals(readDay, first.readDay());
        assertEquals(15L, first.progress().get("creditedSeconds"));
        verify(store).creditDay(7L, readDay, 15_000L, 15_000L);

        var replay = new ReadingGrowthService(store, Clock.fixed(lastBeat.plusSeconds(2), ZoneOffset.UTC)).heartbeat(7L, sessionId, 1, true);
        assertEquals(readDay, replay.readDay());
        assertEquals(0, replay.progress().get("creditedSeconds"));
        verify(store, times(1)).creditDay(anyLong(), any(), anyLong(), anyLong());
    }
}
