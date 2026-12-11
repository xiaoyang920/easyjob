package com.easyjob.coin;

import com.easyjob.exception.BusinessException;
import com.easyjob.growth.GrowthValues;
import com.easyjob.mapper.CoinMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/** Single source of truth for coin balance changes and user-facing ledger queries. */
@Service
public class CoinAccountService {
    private static final Map<String, String> DEFAULT_LABELS = Map.ofEntries(
            Map.entry("DAILY_CHECKIN", "每日签到"),
            Map.entry("STREAK_CHECKIN", "连续签到奖励"),
            Map.entry("DAILY_READ", "每日阅读达标"),
            Map.entry("PROFILE_COMPLETE", "完善个人资料"),
            Map.entry("ARTICLE_COIN_OUT", "给文章投币"),
            Map.entry("ARTICLE_COIN_IN", "文章获投结算"),
            Map.entry("SKIN", "购买空间装扮"),
            Map.entry("GROWTH_BUY", "兑换阅读成长套餐"),
            Map.entry("PLUGIN_BUY", "获取 AI 插件"),
            Map.entry("PLUGIN_SALE", "AI 插件出售收益"),
            Map.entry("ADMIN_ADJUSTMENT", "系统调账")
    );

    private final CoinMapper store;

    public CoinAccountService(CoinMapper store) {
        this.store = store;
    }

    public Map<String, Object> lockActiveAccount(Long userId) {
        if (userId == null) throw new BusinessException(401, "请先登录");
        Map<String, Object> account = lockAccount(userId);
        assertActive(account);
        return account;
    }

    public Map<String, Object> lockAccount(Long userId) {
        return store.lockAccount(userId);
    }

    public void assertActive(Map<String, Object> account) {
        if (account == null || !isActiveStatus(account.get("status"))) {
            throw new BusinessException(403, "账号不可用");
        }
    }

    public static boolean isActiveStatus(Object value) {
        if (value instanceof Boolean b) return b;
        if (value instanceof Number n) return n.intValue() != 0;
        return false;
    }

    /** Caller must already hold the row lock on {@code user_info} for {@code userId}. */
    public int creditLocked(Long userId, int currentBalance, int amount, String businessType,
                            String orderId, String refType, String refId, String remark) {
        if (amount <= 0) throw new IllegalArgumentException("Credit amount must be positive");
        if (store.creditCoins(userId, amount) != 1) {
            throw new BusinessException(403, "账号不可用");
        }
        int nextBalance = Math.addExact(currentBalance, amount);
        store.insertLedger(userId, orderId, businessType, amount, nextBalance, refType, refId, trimRemark(remark));
        return nextBalance;
    }

    /** Caller must already hold the row lock on {@code user_info} for {@code userId}. */
    public int debitLocked(Long userId, int currentBalance, int amount, String businessType,
                           String orderId, String refType, String refId, String remark) {
        if (amount <= 0) throw new IllegalArgumentException("Debit amount must be positive");
        if (currentBalance < amount || store.debitCoins(userId, amount) != 1) {
            throw new BusinessException(409, "硬币余额不足");
        }
        int nextBalance = currentBalance - amount;
        store.insertLedger(userId, orderId, businessType, -amount, nextBalance, refType, refId, trimRemark(remark));
        return nextBalance;
    }

    @Transactional(readOnly = true)
    public Map<String, Object> ledger(Long userId, int page, int size, String direction) {
        if (userId == null) throw new BusinessException(401, "请先登录");
        int safePage = Math.max(1, page);
        int safeSize = Math.min(50, Math.max(1, size));
        String normalizedDir = normalizeDirection(direction);
        int offset = (safePage - 1) * safeSize;
        long total = store.countLedger(userId, normalizedDir);
        List<Map<String, Object>> rows = store.listLedger(userId, normalizedDir, offset, safeSize).stream()
                .map(this::toLedgerView)
                .toList();
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("list", rows);
        result.put("total", total);
        result.put("page", safePage);
        result.put("size", safeSize);
        result.put("direction", normalizedDir);
        return result;
    }

    private Map<String, Object> toLedgerView(Map<String, Object> row) {
        String businessType = String.valueOf(row.getOrDefault("business_type", ""));
        String remark = row.get("remark") == null ? null : String.valueOf(row.get("remark"));
        if (remark == null || remark.isBlank()) {
            remark = DEFAULT_LABELS.getOrDefault(businessType, businessType);
        }
        Map<String, Object> view = new LinkedHashMap<>();
        view.put("ledgerId", String.valueOf(row.get("ledger_id")));
        view.put("orderId", row.get("order_id"));
        view.put("businessType", businessType);
        view.put("label", DEFAULT_LABELS.getOrDefault(businessType, businessType));
        view.put("refType", row.get("ref_type"));
        view.put("refId", row.get("ref_id"));
        view.put("remark", remark);
        view.put("delta", intVal(row.get("delta")));
        view.put("balanceAfter", row.get("balance_after") == null ? null : intVal(row.get("balance_after")));
        view.put("createdAt", GrowthValues.instant(row.get("created_at")).toString());
        return view;
    }

    private String normalizeDirection(String direction) {
        if (direction == null || direction.isBlank()) return "ALL";
        String upper = direction.trim().toUpperCase(Locale.ROOT);
        return switch (upper) {
            case "IN", "OUT", "ALL" -> upper;
            default -> throw new BusinessException(400, "无效的筛选类型");
        };
    }

    static String trimRemark(String remark) {
        if (remark == null) return null;
        String clean = remark.strip();
        return clean.length() <= 120 ? clean : clean.substring(0, 119) + "…";
    }

    public static int intVal(Object value) {
        return value instanceof Number n ? n.intValue() : 0;
    }

    static long longVal(Object value) {
        return value instanceof Number n ? n.longValue() : 0L;
    }
}
