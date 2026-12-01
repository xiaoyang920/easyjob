package com.easyjob.coin;

import com.easyjob.exception.BusinessException;
import com.easyjob.mapper.CoinMapper;
import com.github.benmanes.caffeine.cache.Cache;
import com.github.benmanes.caffeine.cache.Caffeine;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.sql.Date;
import java.sql.Timestamp;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import static com.easyjob.coin.CoinAccountService.intVal;
import static com.easyjob.coin.CoinAccountService.longVal;

/** Daily check-in, reading milestones, profile completion rewards, and wallet summary. */
@Service
public class CoinTaskService {
    public static final ZoneId SHANGHAI = ZoneId.of("Asia/Shanghai");
    public static final int CHECKIN_BASE_REWARD = 1;
    public static final int CHECKIN_STREAK_CYCLE = 7;
    public static final int CHECKIN_STREAK_BONUS = 2;
    public static final int CHECKIN_READ_SECONDS = 15;
    public static final int READ_LIGHT_SECONDS = 5 * 60;
    public static final int READ_DEEP_SECONDS = 15 * 60;
    public static final int READ_REWARD = 1;
    public static final int PROFILE_REWARD = 3;

    private final CoinMapper store;
    private final CoinAccountService accountService;
    private final Clock clock;
    private final Cache<CheckinDay, Boolean> settledCheckins = Caffeine.newBuilder()
            .maximumSize(10_000).expireAfterWrite(Duration.ofDays(1)).build();

    private record CheckinDay(Long userId, LocalDate day) {}

    @Autowired
    public CoinTaskService(CoinMapper store, CoinAccountService accountService) {
        this(store, accountService, Clock.systemUTC());
    }

    CoinTaskService(CoinMapper store, CoinAccountService accountService, Clock clock) {
        this.store = store;
        this.accountService = accountService;
        this.clock = clock;
    }

    @Transactional(readOnly = true)
    public Map<String, Object> summary(Long userId) {
        if (userId == null) throw new BusinessException(401, "请先登录");
        Map<String, Object> account = store.findAccount(userId);
        accountService.assertActive(account);

        LocalDate today = today();
        String dayKey = today.toString();
        Set<String> claimed = new HashSet<>();
        for (Map<String, Object> row : store.listTaskClaims(userId, List.of(dayKey, "ONCE"))) {
            claimed.add(row.get("task_code") + ":" + row.get("period_key"));
        }

        Map<String, Object> stat = store.findCheckinStat(userId);
        LocalDate lastCheckin = toLocalDate(stat == null ? null : stat.get("last_checkin_date"));
        boolean checkedInToday = today.equals(lastCheckin);
        int rawStreak = stat == null ? 0 : intVal(stat.get("current_streak"));
        int effectiveStreak = (checkedInToday || today.minusDays(1).equals(lastCheckin)) ? rawStreak : 0;
        int longestStreak = stat == null ? 0 : intVal(stat.get("longest_streak"));
        int totalDays = stat == null ? 0 : intVal(stat.get("total_days"));
        int rem = effectiveStreak % CHECKIN_STREAK_CYCLE;
        int daysToBonus = rem == 0 && !checkedInToday ? CHECKIN_STREAK_CYCLE : (rem == 0 ? CHECKIN_STREAK_CYCLE : CHECKIN_STREAK_CYCLE - rem);

        Long dailyReadMillis = store.findDailyReadMillis(userId, today);
        int todayReadSeconds = (int) (dailyReadMillis == null ? 0L : Math.max(0L, dailyReadMillis / 1000L));
        int profileSteps = profileCompletedSteps(account);

        Map<String, Object> pool = store.findIncomePool(userId);
        int pendingReceived = pool == null ? 0 : intVal(pool.get("pending_received_coins"));
        long totalReceived = pool == null ? 0L : longVal(pool.get("total_received_coins"));
        long totalSettled = pool == null ? 0L : longVal(pool.get("total_settled_coins"));

        Timestamp startAt = Timestamp.from(today.atStartOfDay(SHANGHAI).toInstant());
        Timestamp endAt = Timestamp.from(today.plusDays(1).atStartOfDay(SHANGHAI).toInstant());
        Long rewardedGrowthMillis = store.sumTodayCoinGrowthMillis(userId, startAt, endAt);
        int rewardedGrowthCoins = (int) (rewardedGrowthMillis == null ? 0L
                : Math.min(ArticleCoinService.MAX_DAILY_GROWTH_COINS, rewardedGrowthMillis / (ArticleCoinService.GROWTH_SECONDS_PER_COIN * 1000L)));

        List<Map<String, Object>> tasks = new ArrayList<>();
        tasks.add(taskView("DAILY_CHECKIN", "每日签到",
                "阅读他人公开文章累计满 " + CHECKIN_READ_SECONDS + " 秒自动签到 +1 硬币，每连续签到 7 天额外 +2 硬币",
                CHECKIN_BASE_REWARD, "DAILY",
                checkedInToday ? "CLAIMED"
                        : (todayReadSeconds >= CHECKIN_READ_SECONDS ? "CLAIMABLE" : "LOCKED"),
                Math.min(todayReadSeconds, CHECKIN_READ_SECONDS), CHECKIN_READ_SECONDS, "秒"));
        tasks.add(taskView("DAILY_READ_5M", "每日阅读 5 分钟",
                "阅读他人公开文章累计满 5 分钟即可领取",
                READ_REWARD, "DAILY",
                claimed.contains("DAILY_READ_5M:" + dayKey) ? "CLAIMED"
                        : (todayReadSeconds >= READ_LIGHT_SECONDS ? "CLAIMABLE" : "LOCKED"),
                Math.min(todayReadSeconds, READ_LIGHT_SECONDS), READ_LIGHT_SECONDS, "秒"));
        tasks.add(taskView("DAILY_READ_15M", "每日深度阅读 15 分钟",
                "当日有效阅读累计满 15 分钟再领 1 硬币",
                READ_REWARD, "DAILY",
                claimed.contains("DAILY_READ_15M:" + dayKey) ? "CLAIMED"
                        : (todayReadSeconds >= READ_DEEP_SECONDS ? "CLAIMABLE" : "LOCKED"),
                Math.min(todayReadSeconds, READ_DEEP_SECONDS), READ_DEEP_SECONDS, "秒"));
        tasks.add(taskView("PROFILE_COMPLETE", "完善个人资料",
                "上传头像并填写个人简介，一次性奖励 3 硬币",
                PROFILE_REWARD, "ONCE",
                claimed.contains("PROFILE_COMPLETE:ONCE") ? "CLAIMED"
                        : (profileSteps >= 2 ? "CLAIMABLE" : "LOCKED"),
                profileSteps, 2, "项"));

        Map<String, Object> checkin = new LinkedHashMap<>();
        checkin.put("checkedInToday", checkedInToday);
        checkin.put("currentStreak", effectiveStreak);
        checkin.put("longestStreak", longestStreak);
        checkin.put("totalDays", totalDays);
        checkin.put("daysToNextBonus", daysToBonus);
        checkin.put("baseReward", CHECKIN_BASE_REWARD);
        checkin.put("streakCycle", CHECKIN_STREAK_CYCLE);
        checkin.put("streakBonus", CHECKIN_STREAK_BONUS);
        checkin.put("requiredReadSeconds", CHECKIN_READ_SECONDS);

        Map<String, Object> authorPool = new LinkedHashMap<>();
        authorPool.put("pendingReceivedCoins", pendingReceived);
        authorPool.put("settleStep", ArticleCoinService.AUTHOR_SETTLE_STEP);
        authorPool.put("totalReceivedCoins", totalReceived);
        authorPool.put("totalSettledCoins", totalSettled);

        Map<String, Object> coinGrowth = new LinkedHashMap<>();
        coinGrowth.put("rewardedCoinsToday", rewardedGrowthCoins);
        coinGrowth.put("maxDailyCoins", ArticleCoinService.MAX_DAILY_GROWTH_COINS);
        coinGrowth.put("secondsPerCoin", ArticleCoinService.GROWTH_SECONDS_PER_COIN);

        Map<String, Object> result = new LinkedHashMap<>();
        result.put("currentBalance", intVal(account.get("current_coin_count")));
        result.put("totalEarned", intVal(account.get("total_coin_count")));
        result.put("todayReadSeconds", todayReadSeconds);
        result.put("checkin", checkin);
        result.put("authorCoinPool", authorPool);
        result.put("coinGrowthReward", coinGrowth);
        result.put("tasks", tasks);
        return result;
    }

    public boolean isAutoCheckinEligible(Long userId, LocalDate day) {
        CheckinDay key = new CheckinDay(userId, day);
        if (Boolean.TRUE.equals(settledCheckins.getIfPresent(key))) return false;

        Map<String, Object> stat = store.findCheckinStat(userId);
        LocalDate lastDate = toLocalDate(stat == null ? null : stat.get("last_checkin_date"));
        if (lastDate != null && !lastDate.isBefore(day)) {
            settledCheckins.put(key, true);
            return false;
        }
        Long millis = store.findDailyReadMillis(userId, day);
        return millis != null && millis / 1000L >= CHECKIN_READ_SECONDS;
    }

    @Transactional
    public Map<String, Object> checkin(Long userId) {
        return checkinForDay(userId, today());
    }

    @Transactional
    public Map<String, Object> checkinForReadingDay(Long userId, LocalDate day) {
        return checkinForDay(userId, day);
    }

    private Map<String, Object> checkinForDay(Long userId, LocalDate day) {
        Map<String, Object> account = accountService.lockActiveAccount(userId);
        int balance = intVal(account.get("current_coin_count"));
        String dayKey = day.toString();

        Map<String, Object> stat = store.lockCheckinStat(userId);
        LocalDate lastDate = toLocalDate(stat == null ? null : stat.get("last_checkin_date"));
        // A delayed heartbeat cannot overwrite streak statistics for a later date.
        if (lastDate != null && !lastDate.isBefore(day)) {
            Map<String, Object> view = new LinkedHashMap<>();
            view.put("alreadyCheckedIn", true);
            view.put("rewardCoins", 0);
            view.put("baseReward", 0);
            view.put("streakBonus", 0);
            view.put("currentStreak", intVal(stat.get("current_streak")));
            view.put("longestStreak", intVal(stat.get("longest_streak")));
            view.put("totalDays", intVal(stat.get("total_days")));
            view.put("balance", balance);
            return view;
        }

        Long dailyReadMillis = store.findDailyReadMillis(userId, day);
        long todayReadSeconds = dailyReadMillis == null ? 0L : dailyReadMillis / 1000L;
        if (todayReadSeconds < CHECKIN_READ_SECONDS) {
            throw new BusinessException(409, "今日有效阅读他人公开文章尚未满 " + CHECKIN_READ_SECONDS + " 秒");
        }

        int nextStreak = day.minusDays(1).equals(lastDate) ? intVal(stat.get("current_streak")) + 1 : 1;
        int nextLongest = Math.max(stat == null ? 0 : intVal(stat.get("longest_streak")), nextStreak);
        int nextTotal = (stat == null ? 0 : intVal(stat.get("total_days"))) + 1;
        int streakBonus = (nextStreak % CHECKIN_STREAK_CYCLE == 0) ? CHECKIN_STREAK_BONUS : 0;

        String baseOrderId = UUID.randomUUID().toString();
        if (store.insertTaskClaim(userId, "DAILY_CHECKIN", dayKey, CHECKIN_BASE_REWARD, baseOrderId) == 1) {
            balance = accountService.creditLocked(userId, balance, CHECKIN_BASE_REWARD,
                    "DAILY_CHECKIN", baseOrderId, "TASK", "DAILY_CHECKIN", "每日签到奖励");
        }
        if (streakBonus > 0) {
            String bonusOrderId = UUID.randomUUID().toString();
            if (store.insertTaskClaim(userId, "STREAK_CHECKIN", dayKey, streakBonus, bonusOrderId) == 1) {
                balance = accountService.creditLocked(userId, balance, streakBonus,
                        "STREAK_CHECKIN", bonusOrderId, "TASK", "STREAK_CHECKIN",
                        "连续签到 " + nextStreak + " 天额外奖励");
            }
        }
        store.upsertCheckinStat(userId, day, nextStreak, nextLongest, nextTotal);

        Map<String, Object> view = new LinkedHashMap<>();
        view.put("alreadyCheckedIn", false);
        view.put("rewardCoins", CHECKIN_BASE_REWARD + streakBonus);
        view.put("baseReward", CHECKIN_BASE_REWARD);
        view.put("streakBonus", streakBonus);
        view.put("currentStreak", nextStreak);
        view.put("longestStreak", nextLongest);
        view.put("totalDays", nextTotal);
        view.put("balance", balance);
        return view;
    }

    @Transactional
    public Map<String, Object> claimTask(Long userId, String rawTaskCode) {
        if (rawTaskCode == null || rawTaskCode.isBlank()) throw new BusinessException(400, "缺少任务编码");
        String taskCode = rawTaskCode.trim().toUpperCase(Locale.ROOT);
        if ("DAILY_CHECKIN".equals(taskCode)) {
            Map<String, Object> checked = checkin(userId);
            Map<String, Object> view = new LinkedHashMap<>(checked);
            view.put("taskCode", taskCode);
            view.put("alreadyClaimed", checked.get("alreadyCheckedIn"));
            return view;
        }

        Map<String, Object> account = accountService.lockActiveAccount(userId);
        int balance = intVal(account.get("current_coin_count"));
        LocalDate today = today();
        String dayKey = today.toString();

        String periodKey;
        int reward;
        String businessType;
        String remark;

        switch (taskCode) {
            case "DAILY_READ_5M" -> {
                Long millis = store.findDailyReadMillis(userId, today);
                long seconds = millis == null ? 0L : millis / 1000L;
                if (seconds < READ_LIGHT_SECONDS) throw new BusinessException(409, "今日有效阅读尚未满 5 分钟");
                periodKey = dayKey;
                reward = READ_REWARD;
                businessType = "DAILY_READ";
                remark = "每日有效阅读满 5 分钟奖励";
            }
            case "DAILY_READ_15M" -> {
                Long millis = store.findDailyReadMillis(userId, today);
                long seconds = millis == null ? 0L : millis / 1000L;
                if (seconds < READ_DEEP_SECONDS) throw new BusinessException(409, "今日有效阅读尚未满 15 分钟");
                periodKey = dayKey;
                reward = READ_REWARD;
                businessType = "DAILY_READ";
                remark = "每日有效阅读满 15 分钟奖励";
            }
            case "PROFILE_COMPLETE" -> {
                if (profileCompletedSteps(account) < 2) {
                    throw new BusinessException(409, "请先完善头像和个人简介后再领取");
                }
                periodKey = "ONCE";
                reward = PROFILE_REWARD;
                businessType = "PROFILE_COMPLETE";
                remark = "完善个人资料一次性奖励";
            }
            default -> throw new BusinessException(404, "任务不存在");
        }

        String orderId = UUID.randomUUID().toString();
        boolean inserted = store.insertTaskClaim(userId, taskCode, periodKey, reward, orderId) == 1;
        if (inserted) {
            balance = accountService.creditLocked(userId, balance, reward, businessType, orderId, "TASK", taskCode, remark);
        }

        Map<String, Object> view = new LinkedHashMap<>();
        view.put("taskCode", taskCode);
        view.put("alreadyClaimed", !inserted);
        view.put("rewardCoins", inserted ? reward : 0);
        view.put("balance", balance);
        return view;
    }

    private Map<String, Object> taskView(String code, String title, String description, int rewardCoins,
                                         String periodType, String status, int progress, int target, String unit) {
        Map<String, Object> item = new LinkedHashMap<>();
        item.put("code", code);
        item.put("title", title);
        item.put("description", description);
        item.put("rewardCoins", rewardCoins);
        item.put("periodType", periodType);
        item.put("status", status);
        item.put("progress", progress);
        item.put("target", target);
        item.put("unit", unit);
        return item;
    }

    private int profileCompletedSteps(Map<String, Object> account) {
        int steps = 0;
        Object avatar = account.get("avatar");
        Object intro = account.get("person_introduction");
        if (avatar != null && !String.valueOf(avatar).isBlank()) steps++;
        if (intro != null && !String.valueOf(intro).isBlank()) steps++;
        return steps;
    }

    private LocalDate today() {
        return Instant.now(clock).atZone(SHANGHAI).toLocalDate();
    }

    private LocalDate toLocalDate(Object value) {
        if (value == null) return null;
        if (value instanceof LocalDate ld) return ld;
        if (value instanceof Date d) return d.toLocalDate();
        return LocalDate.parse(String.valueOf(value).substring(0, 10));
    }
}
