package com.easyjob.coin;

import com.easyjob.agent.component.ArticleIndexPublisher;
import com.easyjob.controller.ReadingController;
import com.easyjob.entity.Article;
import com.easyjob.entity.UserAction;
import com.easyjob.exception.BusinessException;
import com.easyjob.mapper.ArticleMapper;
import com.easyjob.mapper.CoinMapper;
import com.easyjob.mapper.GrowthMapper;
import com.easyjob.mapper.ReadingGrowthMapper;
import com.easyjob.mapper.UserActionMapper;
import com.easyjob.mapper.UserMapper;
import com.easyjob.service.ReadingGrowthService;
import com.easyjob.service.ReadingGrowthService.HeartbeatResult;
import com.easyjob.service.impl.NotificationServiceImpl;
import com.easyjob.utils.UserContext;
import com.easyjob.vo.ResponseVO;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.mockito.ArgumentCaptor;
import org.mockito.InOrder;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.TransactionStatus;
import org.springframework.transaction.support.SimpleTransactionStatus;

import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class CoinSystemTests {

    private static PlatformTransactionManager noopTxManager() {
        return new PlatformTransactionManager() {
            @Override
            public TransactionStatus getTransaction(TransactionDefinition definition) {
                return new SimpleTransactionStatus();
            }
            @Override
            public void commit(TransactionStatus status) {}
            @Override
            public void rollback(TransactionStatus status) {}
        };
    }

    @Test
    void checkinGrantsStreakBonusOnSeventhDayAndIsIdempotent() {
        CoinMapper mapper = mock(CoinMapper.class);
        CoinAccountService accountService = new CoinAccountService(mapper);
        Clock fixed = Clock.fixed(Instant.parse("2026-11-24T04:00:00Z"), ZoneOffset.UTC);
        CoinTaskService service = new CoinTaskService(mapper, accountService, fixed);

        when(mapper.lockAccount(10L)).thenReturn(Map.of("user_id", 10L, "current_coin_count", 5, "total_coin_count", 5, "status", Boolean.TRUE));
        when(mapper.findDailyReadMillis(10L, LocalDate.of(2026, 11, 24))).thenReturn(15_000L);
        when(mapper.lockCheckinStat(10L)).thenReturn(Map.of(
                "user_id", 10L,
                "last_checkin_date", LocalDate.of(2026, 11, 23),
                "current_streak", 6,
                "longest_streak", 6,
                "total_days", 6));
        when(mapper.insertTaskClaim(eq(10L), anyString(), eq("2026-11-24"), anyInt(), anyString())).thenReturn(1);
        when(mapper.creditCoins(eq(10L), anyInt())).thenReturn(1);

        Map<String, Object> res = service.checkin(10L);
        assertEquals(false, res.get("alreadyCheckedIn"));
        assertEquals(3, res.get("rewardCoins"));
        assertEquals(2, res.get("streakBonus"));
        assertEquals(7, res.get("currentStreak"));
        assertEquals(8, res.get("balance"));
        verify(mapper).creditCoins(10L, 1);
        verify(mapper).creditCoins(10L, 2);

        when(mapper.lockAccount(10L)).thenReturn(Map.of("user_id", 10L, "current_coin_count", 8, "total_coin_count", 8, "status", 1));
        when(mapper.lockCheckinStat(10L)).thenReturn(Map.of(
                "user_id", 10L,
                "last_checkin_date", LocalDate.of(2026, 11, 24),
                "current_streak", 7,
                "longest_streak", 7,
                "total_days", 7));
        Map<String, Object> replay = service.checkin(10L);
        assertEquals(true, replay.get("alreadyCheckedIn"));
        assertEquals(0, replay.get("rewardCoins"));
        assertEquals(8, replay.get("balance"));
    }

    @Test
    void checkinAndDailyClaimBothRequireFifteenSecondsOfReading() {
        CoinMapper mapper = mock(CoinMapper.class);
        CoinAccountService accountService = new CoinAccountService(mapper);
        Clock fixed = Clock.fixed(Instant.parse("2026-11-24T04:00:00Z"), ZoneOffset.UTC);
        CoinTaskService service = new CoinTaskService(mapper, accountService, fixed);

        when(mapper.lockAccount(10L)).thenReturn(Map.of("user_id", 10L, "current_coin_count", 5, "total_coin_count", 5, "status", Boolean.TRUE));
        when(mapper.lockCheckinStat(10L)).thenReturn(null);
        when(mapper.findCheckinStat(10L)).thenReturn(null);
        LocalDate day = LocalDate.of(2026, 11, 24);
        when(mapper.findDailyReadMillis(10L, day)).thenReturn(14_999L);

        assertFalse(service.isAutoCheckinEligible(10L, day));
        BusinessException directErr = assertThrows(BusinessException.class, () -> service.checkin(10L));
        assertEquals(409, directErr.getCode());
        BusinessException claimErr = assertThrows(BusinessException.class, () -> service.claimTask(10L, "DAILY_CHECKIN"));
        assertEquals(409, claimErr.getCode());
        verify(mapper, never()).creditCoins(anyLong(), anyInt());

        when(mapper.findDailyReadMillis(10L, day)).thenReturn(15_000L);
        assertTrue(service.isAutoCheckinEligible(10L, day));
    }

    @Test
    void autoCheckinKeepsTheReadingDayAfterMidnightAndStopsQueryingOnceSettled() {
        CoinMapper mapper = mock(CoinMapper.class);
        Clock afterMidnight = Clock.fixed(Instant.parse("2026-11-24T16:00:01Z"), ZoneOffset.UTC);
        CoinTaskService service = new CoinTaskService(mapper, new CoinAccountService(mapper), afterMidnight);
        LocalDate readDay = LocalDate.of(2026, 11, 24);
        LocalDate nextDay = readDay.plusDays(1);
        when(mapper.lockAccount(10L)).thenReturn(Map.of("current_coin_count", 5, "status", true));
        when(mapper.findDailyReadMillis(10L, readDay)).thenReturn(15_000L);
        when(mapper.insertTaskClaim(eq(10L), eq("DAILY_CHECKIN"), eq(readDay.toString()), eq(1), anyString()))
                .thenReturn(1);
        when(mapper.creditCoins(10L, 1)).thenReturn(1);

        assertTrue(service.isAutoCheckinEligible(10L, readDay));
        Map<String, Object> result = service.checkinForReadingDay(10L, readDay);
        assertEquals(1, result.get("rewardCoins"));
        verify(mapper).upsertCheckinStat(10L, readDay, 1, 1, 1);
        verify(mapper, never()).findDailyReadMillis(10L, nextDay);

        when(mapper.findCheckinStat(10L)).thenReturn(Map.of("last_checkin_date", readDay));
        assertFalse(service.isAutoCheckinEligible(10L, readDay));
        clearInvocations(mapper);
        assertFalse(service.isAutoCheckinEligible(10L, readDay));
        verifyNoInteractions(mapper);

        when(mapper.findDailyReadMillis(10L, nextDay)).thenReturn(15_000L);
        assertTrue(service.isAutoCheckinEligible(10L, nextDay));
    }

    @Test
    void delayedAutoCheckinCannotOverwriteAStreakThatAlreadyAdvanced() {
        CoinMapper mapper = mock(CoinMapper.class);
        CoinTaskService service = new CoinTaskService(mapper, new CoinAccountService(mapper));
        LocalDate readDay = LocalDate.of(2026, 11, 24);
        when(mapper.lockAccount(10L)).thenReturn(Map.of("current_coin_count", 6, "status", true));
        when(mapper.lockCheckinStat(10L)).thenReturn(Map.of("last_checkin_date", readDay.plusDays(1),
                "current_streak", 2, "longest_streak", 7, "total_days", 8));

        Map<String, Object> result = service.checkinForReadingDay(10L, readDay);
        assertEquals(0, result.get("rewardCoins"));
        assertEquals(2, result.get("currentStreak"));
        verify(mapper, never()).insertTaskClaim(anyLong(), anyString(), anyString(), anyInt(), anyString());
        verify(mapper, never()).upsertCheckinStat(anyLong(), any(), anyInt(), anyInt(), anyInt());
    }

    @Test
    void committedReadingSurvivesFailedCheckinAndRetryUsesTheSameDay() {
        ReadingGrowthService growth = mock(ReadingGrowthService.class);
        CoinTaskService tasks = mock(CoinTaskService.class);
        ReadingController controller = new ReadingController(growth, tasks);
        LocalDate readDay = LocalDate.of(2026, 11, 24);

        Map<String, Object> progress = Map.of("level", 0, "totalSeconds", 15L, "creditedSeconds", 15L);
        Map<String, Object> replay = Map.of("level", 0, "totalSeconds", 15L, "creditedSeconds", 0);
        when(growth.heartbeat(10L, "sid-1", 1L, true)).thenReturn(
                new HeartbeatResult(progress, readDay), new HeartbeatResult(replay, readDay));
        when(tasks.isAutoCheckinEligible(10L, readDay)).thenReturn(true);
        Map<String, Object> reward = Map.of("alreadyCheckedIn", false, "rewardCoins", 1, "streakBonus", 0, "currentStreak", 2, "balance", 6);
        when(tasks.checkinForReadingDay(10L, readDay))
                .thenThrow(new BusinessException(403, "账号已被禁用")).thenReturn(reward);

        UserContext.setUserId(10L);
        try {
            ResponseVO<?> isolated = controller.beat(new ReadingController.Beat("sid-1", 1L, true));
            assertEquals(progress, isolated.getData());

            ResponseVO<?> ok = controller.beat(new ReadingController.Beat("sid-1", 1L, true));
            Map<?, ?> data = (Map<?, ?>) ok.getData();
            assertEquals(15L, data.get("totalSeconds"));
            assertEquals(0, data.get("creditedSeconds"));
            assertEquals(reward, data.get("autoCheckin"));

            InOrder order = inOrder(growth, tasks);
            order.verify(growth).heartbeat(10L, "sid-1", 1L, true);
            order.verify(tasks).isAutoCheckinEligible(10L, readDay);
            order.verify(tasks).checkinForReadingDay(10L, readDay);
        } finally {
            UserContext.clear();
        }
    }

    @Test
    void dailyReadingTaskEnforcesThresholdBeforeClaim() {
        CoinMapper mapper = mock(CoinMapper.class);
        CoinAccountService accountService = new CoinAccountService(mapper);
        Clock fixed = Clock.fixed(Instant.parse("2026-11-24T04:00:00Z"), ZoneOffset.UTC);
        CoinTaskService service = new CoinTaskService(mapper, accountService, fixed);

        when(mapper.lockAccount(10L)).thenReturn(Map.of("user_id", 10L, "current_coin_count", 5, "total_coin_count", 5, "status", Boolean.TRUE));
        when(mapper.findDailyReadMillis(10L, LocalDate.of(2026, 11, 24))).thenReturn(120_000L);

        BusinessException err = assertThrows(BusinessException.class, () -> service.claimTask(10L, "DAILY_READ_5M"));
        assertEquals(409, err.getCode());

        when(mapper.findDailyReadMillis(10L, LocalDate.of(2026, 11, 24))).thenReturn(320_000L);
        when(mapper.insertTaskClaim(eq(10L), eq("DAILY_READ_5M"), eq("2026-11-24"), eq(1), anyString())).thenReturn(1);
        when(mapper.creditCoins(10L, 1)).thenReturn(1);

        Map<String, Object> claimed = service.claimTask(10L, "DAILY_READ_5M");
        assertEquals(false, claimed.get("alreadyClaimed"));
        assertEquals(1, claimed.get("rewardCoins"));
        assertEquals(6, claimed.get("balance"));
    }

    @Test
    void articleCoinBurnsFourFifthsSettlesEveryFiveAndCapsDailyGrowth() {
        CoinMapper coinMapper = mock(CoinMapper.class);
        CoinAccountService accountService = new CoinAccountService(coinMapper);
        ArticleMapper articleMapper = mock(ArticleMapper.class);
        UserActionMapper actionMapper = mock(UserActionMapper.class);
        UserMapper userMapper = mock(UserMapper.class);
        ReadingGrowthMapper readingMapper = mock(ReadingGrowthMapper.class);
        GrowthMapper growthMapper = mock(GrowthMapper.class);
        ArticleIndexPublisher publisher = mock(ArticleIndexPublisher.class);
        NotificationServiceImpl notify = mock(NotificationServiceImpl.class);
        Clock fixed = Clock.fixed(Instant.parse("2026-11-24T04:00:00Z"), ZoneOffset.UTC);

        ArticleCoinService service = new ArticleCoinService(
                coinMapper, accountService, articleMapper, actionMapper, userMapper,
                readingMapper, growthMapper, publisher, notify, noopTxManager(), fixed);

        Article article = new Article();
        article.setArticleId(100L);
        article.setUserId(2L);
        article.setTitle("Spring 并发实战");
        article.setStatus(1);
        article.setDeleted(0);
        article.setIsOriginal(1);
        article.setCoinCount(3);
        article.setLikeCount(10);

        when(articleMapper.selectInteractionCounts(100L)).thenReturn(article);
        when(articleMapper.lockForInteraction(100L)).thenReturn(article);
        when(coinMapper.lockAccountsInOrder(2L, 9L)).thenReturn(List.of(
                Map.of("user_id", 2L, "current_coin_count", 20, "total_coin_count", 20, "status", 1),
                Map.of("user_id", 9L, "current_coin_count", 10, "total_coin_count", 10, "status", 1)
        ));
        when(coinMapper.findLedgerByOrder(anyString(), eq("ARTICLE_COIN_OUT"))).thenReturn(null);
        when(coinMapper.debitCoins(9L, 2)).thenReturn(1);
        when(coinMapper.creditCoins(2L, 1)).thenReturn(1);
        // Author already has 4 pending coins -> +2 reaches 6 -> settles 1 coin, 1 remaining (4 burned).
        when(coinMapper.lockIncomePool(2L)).thenReturn(Map.of(
                "user_id", 2L, "pending_received_coins", 4, "total_received_coins", 4L, "total_settled_coins", 0L));
        when(actionMapper.selectOne(any())).thenReturn(null);
        when(actionMapper.insert(any(UserAction.class))).thenReturn(1);
        // Reader already received 4 coins worth of growth today (240_000ms) -> only 1 more coin (+60s) eligible.
        when(coinMapper.sumTodayCoinGrowthMillis(eq(9L), any(), any())).thenReturn(240_000L);
        when(readingMapper.lockProgress(9L)).thenReturn(Map.of(
                "total_millis", 600_000L, "purchased_millis", 0L, "earned_level", 1));
        when(readingMapper.findRules()).thenReturn(List.of(
                Map.of("level", 1, "minSeconds", 60L),
                Map.of("level", 2, "minSeconds", 3600L)));

        UUID reqId = UUID.randomUUID();
        Map<String, Object> result = service.coinArticle(9L, 100L, 2, false, reqId);

        // Verified ascending lock order (2 before 9) even though payer=9 > author=2.
        verify(coinMapper).lockAccountsInOrder(2L, 9L);
        assertEquals(5, result.get("articleCoinCount"));
        assertEquals(2, result.get("userCoinedCount"));
        assertEquals(8, result.get("balance"));
        assertEquals(1, result.get("authorSettledCoins"));
        assertEquals(1, result.get("authorPoolPending"));
        assertEquals(60, result.get("growthBonusSeconds"));
        verify(coinMapper).updateIncomePool(2L, 1, 2, 1);
        verify(coinMapper).creditCoins(2L, 1);
        verify(coinMapper).insertGrowthReward(9L, reqId.toString(), 60_000L);
        verify(notify).send(any());
    }

    @ParameterizedTest
    @ValueSource(ints = {0, 1})
    void articleCoinOnlyAcceptsOnePaymentPerArticle(int isOriginal) {
        CoinMapper coinMapper = mock(CoinMapper.class);
        ArticleMapper articleMapper = mock(ArticleMapper.class);
        UserActionMapper actionMapper = mock(UserActionMapper.class);
        ArticleCoinService service = new ArticleCoinService(
                coinMapper, new CoinAccountService(coinMapper), articleMapper, actionMapper,
                mock(UserMapper.class), mock(ReadingGrowthMapper.class), mock(GrowthMapper.class),
                mock(ArticleIndexPublisher.class), mock(NotificationServiceImpl.class), noopTxManager());

        Article article = new Article();
        article.setArticleId(100L);
        article.setUserId(2L);
        article.setStatus(1);
        article.setDeleted(0);
        article.setIsOriginal(isOriginal);
        when(articleMapper.selectInteractionCounts(100L)).thenReturn(article);
        when(articleMapper.lockForInteraction(100L)).thenReturn(article);
        when(coinMapper.lockAccountsInOrder(2L, 9L)).thenReturn(List.of(
                Map.of("user_id", 2L, "current_coin_count", 20, "status", 1),
                Map.of("user_id", 9L, "current_coin_count", 10, "status", 1)));
        when(coinMapper.findLedgerByOrder(anyString(), eq("ARTICLE_COIN_OUT"))).thenReturn(null);

        if (isOriginal == 0) {
            BusinessException overLimit = assertThrows(BusinessException.class,
                    () -> service.coinArticle(9L, 100L, 2, false, UUID.randomUUID()));
            assertEquals(400, overLimit.getCode());
            verify(coinMapper, never()).debitCoins(anyLong(), anyInt());
        }

        when(coinMapper.debitCoins(9L, 1)).thenReturn(1);
        when(coinMapper.sumTodayCoinGrowthMillis(eq(9L), any(), any())).thenReturn(300_000L);
        when(actionMapper.insert(any(UserAction.class))).thenReturn(1);
        UUID requestId = UUID.randomUUID();
        assertEquals(1, service.coinArticle(9L, 100L, 1, false, requestId).get("userCoinedCount"));

        ArgumentCaptor<UserAction> saved = ArgumentCaptor.forClass(UserAction.class);
        verify(actionMapper).insert(saved.capture());
        when(actionMapper.selectOne(any())).thenReturn(saved.getValue(), null, saved.getValue());
        when(coinMapper.findLedgerByOrder(requestId.toString(), "ARTICLE_COIN_OUT"))
                .thenReturn(Map.of("user_id", 9L, "ref_id", "100"));

        Map<String, Object> replay = service.coinArticle(9L, 100L, 1, false, requestId);
        assertEquals(true, replay.get("replayed"));
        assertEquals(1, replay.get("userCoinedCount"));
        BusinessException duplicate = assertThrows(BusinessException.class,
                () -> service.coinArticle(9L, 100L, 1, false, UUID.randomUUID()));
        assertEquals(409, duplicate.getCode());
        verify(coinMapper, times(1)).debitCoins(anyLong(), anyInt());
        verify(articleMapper).changeCoinCount(100L, 1);
    }

    @Test
    void articleCoinRejectsSelfCoining() {
        CoinMapper coinMapper = mock(CoinMapper.class);
        ArticleMapper articleMapper = mock(ArticleMapper.class);
        Article article = new Article();
        article.setArticleId(100L);
        article.setUserId(9L);
        article.setStatus(1);
        article.setDeleted(0);
        when(articleMapper.selectInteractionCounts(100L)).thenReturn(article);

        ArticleCoinService service = new ArticleCoinService(
                coinMapper, new CoinAccountService(coinMapper), articleMapper,
                mock(UserActionMapper.class), mock(UserMapper.class), mock(ReadingGrowthMapper.class),
                mock(GrowthMapper.class), mock(ArticleIndexPublisher.class), mock(NotificationServiceImpl.class),
                noopTxManager());

        BusinessException err = assertThrows(BusinessException.class,
                () -> service.coinArticle(9L, 100L, 1, false, UUID.randomUUID()));
        assertEquals(400, err.getCode());
    }
}
