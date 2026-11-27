package com.easyjob.mapper;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.sql.Timestamp;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/** Database access for coin accounts, ledgers, daily tasks, check-in streaks, and author income settlement. */
@Mapper
public interface CoinMapper {
    Map<String, Object> findAccount(@Param("userId") Long userId);

    Map<String, Object> lockAccount(@Param("userId") Long userId);

    List<Map<String, Object>> lockAccountsInOrder(@Param("firstId") Long firstId, @Param("secondId") Long secondId);

    int creditCoins(@Param("userId") Long userId, @Param("amount") int amount);

    int debitCoins(@Param("userId") Long userId, @Param("amount") int amount);

    int insertLedger(@Param("userId") Long userId,
                     @Param("orderId") String orderId,
                     @Param("businessType") String businessType,
                     @Param("delta") int delta,
                     @Param("balanceAfter") int balanceAfter,
                     @Param("refType") String refType,
                     @Param("refId") String refId,
                     @Param("remark") String remark);

    Map<String, Object> findLedgerByOrder(@Param("orderId") String orderId, @Param("businessType") String businessType);

    List<Map<String, Object>> listLedger(@Param("userId") Long userId,
                                         @Param("direction") String direction,
                                         @Param("offset") int offset,
                                         @Param("limit") int limit);

    long countLedger(@Param("userId") Long userId, @Param("direction") String direction);

    Map<String, Object> findCheckinStat(@Param("userId") Long userId);

    Map<String, Object> lockCheckinStat(@Param("userId") Long userId);

    int upsertCheckinStat(@Param("userId") Long userId,
                          @Param("day") LocalDate day,
                          @Param("currentStreak") int currentStreak,
                          @Param("longestStreak") int longestStreak,
                          @Param("totalDays") int totalDays);

    List<Map<String, Object>> listTaskClaims(@Param("userId") Long userId, @Param("periodKeys") List<String> periodKeys);

    int insertTaskClaim(@Param("userId") Long userId,
                        @Param("taskCode") String taskCode,
                        @Param("periodKey") String periodKey,
                        @Param("rewardCoins") int rewardCoins,
                        @Param("orderId") String orderId);

    Long findDailyReadMillis(@Param("userId") Long userId, @Param("day") LocalDate day);

    int ensureIncomePool(@Param("userId") Long userId);

    Map<String, Object> findIncomePool(@Param("userId") Long userId);

    Map<String, Object> lockIncomePool(@Param("userId") Long userId);

    int updateIncomePool(@Param("userId") Long userId,
                         @Param("pending") int pending,
                         @Param("receivedDelta") int receivedDelta,
                         @Param("settledDelta") int settledDelta);

    Long sumTodayCoinGrowthMillis(@Param("userId") Long userId,
                                  @Param("startAt") Timestamp startAt,
                                  @Param("endAt") Timestamp endAt);

    int insertGrowthReward(@Param("userId") Long userId,
                           @Param("orderId") String orderId,
                           @Param("deltaMillis") long deltaMillis);
}
