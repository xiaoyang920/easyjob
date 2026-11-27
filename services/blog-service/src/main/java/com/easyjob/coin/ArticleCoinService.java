package com.easyjob.coin;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.easyjob.agent.component.ArticleIndexPublisher;
import com.easyjob.constants.RabbitMqConstants;
import com.easyjob.dto.NotificationMessage;
import com.easyjob.entity.Article;
import com.easyjob.entity.User;
import com.easyjob.entity.UserAction;
import com.easyjob.enums.ActionTypeEnum;
import com.easyjob.enums.NotificationTypeEnum;
import com.easyjob.exception.BusinessException;
import com.easyjob.growth.GrowthValues;
import com.easyjob.mapper.ArticleMapper;
import com.easyjob.mapper.CoinMapper;
import com.easyjob.mapper.GrowthMapper;
import com.easyjob.mapper.ReadingGrowthMapper;
import com.easyjob.mapper.UserActionMapper;
import com.easyjob.mapper.UserMapper;
import com.easyjob.service.ReadingGrowthService;
import com.easyjob.service.impl.NotificationServiceImpl;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import java.sql.Timestamp;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import static com.easyjob.coin.CoinAccountService.intVal;

/**
 * Handles article coining with deadlock-free account locking, 4/5 coin burn (every 5 received settles 1 to author),
 * optional simultaneous like, and reader growth-time bonus (+60s per coin, up to 5 coins/day).
 */
@Service
public class ArticleCoinService {
    public static final int MAX_COINS_PER_ARTICLE = 2;
    public static final int AUTHOR_SETTLE_STEP = 5;
    public static final int GROWTH_SECONDS_PER_COIN = 60;
    public static final int MAX_DAILY_GROWTH_COINS = 5;

    private final CoinMapper coinMapper;
    private final CoinAccountService accountService;
    private final ArticleMapper articleMapper;
    private final UserActionMapper userActionMapper;
    private final UserMapper userMapper;
    private final ReadingGrowthMapper readingGrowthMapper;
    private final GrowthMapper growthMapper;
    private final ArticleIndexPublisher articleIndexPublisher;
    private final NotificationServiceImpl notificationService;
    private final TransactionTemplate tx;
    private final Clock clock;

    @Autowired
    public ArticleCoinService(CoinMapper coinMapper,
                              CoinAccountService accountService,
                              ArticleMapper articleMapper,
                              UserActionMapper userActionMapper,
                              UserMapper userMapper,
                              ReadingGrowthMapper readingGrowthMapper,
                              GrowthMapper growthMapper,
                              ArticleIndexPublisher articleIndexPublisher,
                              NotificationServiceImpl notificationService,
                              PlatformTransactionManager txManager) {
        this(coinMapper, accountService, articleMapper, userActionMapper, userMapper, readingGrowthMapper,
                growthMapper, articleIndexPublisher, notificationService, txManager, Clock.systemUTC());
    }

    ArticleCoinService(CoinMapper coinMapper,
                       CoinAccountService accountService,
                       ArticleMapper articleMapper,
                       UserActionMapper userActionMapper,
                       UserMapper userMapper,
                       ReadingGrowthMapper readingGrowthMapper,
                       GrowthMapper growthMapper,
                       ArticleIndexPublisher articleIndexPublisher,
                       NotificationServiceImpl notificationService,
                       PlatformTransactionManager txManager,
                       Clock clock) {
        this.coinMapper = coinMapper;
        this.accountService = accountService;
        this.articleMapper = articleMapper;
        this.userActionMapper = userActionMapper;
        this.userMapper = userMapper;
        this.readingGrowthMapper = readingGrowthMapper;
        this.growthMapper = growthMapper;
        this.articleIndexPublisher = articleIndexPublisher;
        this.notificationService = notificationService;
        this.tx = new TransactionTemplate(txManager);
        this.clock = clock;
    }

    public Map<String, Object> coinArticle(Long payerId, Long articleId, Integer count, Boolean alsoLike, UUID requestId) {
        if (payerId == null) throw new BusinessException(401, "请先登录");
        if (articleId == null || articleId <= 0) throw new BusinessException(400, "文章ID无效");
        if (count == null || count < 1 || count > MAX_COINS_PER_ARTICLE) {
            throw new BusinessException(400, "每次仅支持投 1 或 2 枚硬币");
        }
        if (requestId == null) throw new BusinessException(400, "缺少请求编号");
        boolean wantLike = Boolean.TRUE.equals(alsoLike);

        Article preview = articleMapper.selectInteractionCounts(articleId);
        if (preview == null || !Integer.valueOf(1).equals(preview.getStatus())
                || !Integer.valueOf(0).equals(preview.getDeleted())) {
            throw new BusinessException(404, "文章不存在或未公开");
        }
        Long authorId = preview.getUserId();
        if (payerId.equals(authorId)) {
            throw new BusinessException(400, "不能给自己的文章投币");
        }

        record TxOutcome(Map<String, Object> response, boolean newlyApplied, Article article,
                         int authorSettled, boolean newlyLiked) {}

        TxOutcome outcome = tx.execute(status -> {
            // Lock both accounts in ascending user_id order before locking the article to eliminate A<->B deadlocks.
            long firstId = Math.min(payerId, authorId);
            long secondId = Math.max(payerId, authorId);
            List<Map<String, Object>> lockedAccounts = coinMapper.lockAccountsInOrder(firstId, secondId);
            Map<String, Object> payerAccount = null;
            Map<String, Object> authorAccount = null;
            for (Map<String, Object> row : lockedAccounts) {
                long uid = ((Number) row.get("user_id")).longValue();
                if (uid == payerId) payerAccount = row;
                if (uid == authorId) authorAccount = row;
            }
            accountService.assertActive(payerAccount);
            if (authorAccount == null) throw new BusinessException(404, "文章作者不存在");

            Article article = articleMapper.lockForInteraction(articleId);
            if (article == null || !Integer.valueOf(1).equals(article.getStatus())
                    || !Integer.valueOf(0).equals(article.getDeleted())) {
                throw new BusinessException(404, "文章不存在或未公开");
            }
            if (!authorId.equals(article.getUserId())) {
                throw new BusinessException(409, "文章状态已变更，请重试");
            }

            // Idempotent replay check after acquiring locks.
            String orderId = requestId.toString();
            Map<String, Object> existingLedger = coinMapper.findLedgerByOrder(orderId, "ARTICLE_COIN_OUT");
            if (existingLedger != null) {
                if (((Number) existingLedger.get("user_id")).longValue() != payerId
                        || !String.valueOf(articleId).equals(existingLedger.get("ref_id"))) {
                    throw new BusinessException(409, "请求编号已用于其他操作");
                }
                int userCoined = currentUserCoinCount(articleId, payerId);
                boolean liked = hasLiked(articleId, payerId);
                Map<String, Object> pool = coinMapper.findIncomePool(authorId);
                Map<String, Object> replay = buildResponse(articleId,
                        safeCount(article.getCoinCount()), userCoined,
                        intVal(payerAccount.get("current_coin_count")),
                        liked, safeCount(article.getLikeCount()),
                        0, 0, pool == null ? 0 : intVal(pool.get("pending_received_coins")), true);
                return new TxOutcome(replay, false, article, 0, false);
            }

            if (findAction(articleId, payerId, ActionTypeEnum.ARTICLE_COIN.getCode()) != null) {
                throw new BusinessException(409, "你已经给这篇文章投过币了，每篇只能投一次");
            }
            if (count > 1 && !Integer.valueOf(1).equals(article.getIsOriginal())) {
                throw new BusinessException(400, "转载文章只能投 1 枚硬币");
            }

            int payerBalance = intVal(payerAccount.get("current_coin_count"));
            String titleSnippet = shortTitle(article.getTitle());
            int nextPayerBalance = accountService.debitLocked(payerId, payerBalance, count,
                    "ARTICLE_COIN_OUT", orderId, "ARTICLE", String.valueOf(articleId),
                    "给文章《" + titleSnippet + "》投 " + count + " 枚硬币");

            // Author income pool: burn 4/5 (80%), settle +1 coin to author for every 5 coins received.
            coinMapper.ensureIncomePool(authorId);
            Map<String, Object> pool = coinMapper.lockIncomePool(authorId);
            int nextPoolTotal = (pool == null ? 0 : intVal(pool.get("pending_received_coins"))) + count;
            int authorSettled = nextPoolTotal / AUTHOR_SETTLE_STEP;
            int nextPending = nextPoolTotal % AUTHOR_SETTLE_STEP;
            coinMapper.updateIncomePool(authorId, nextPending, count, authorSettled);

            if (authorSettled > 0 && CoinAccountService.isActiveStatus(authorAccount.get("status"))) {
                int authorBalance = intVal(authorAccount.get("current_coin_count"));
                accountService.creditLocked(authorId, authorBalance, authorSettled,
                        "ARTICLE_COIN_IN", orderId, "ARTICLE", String.valueOf(articleId),
                        "文章获投累计满 5 枚自动结算 +" + authorSettled + " 币");
            }

            // Record user_action(ARTICLE_COIN) and increment article_info.coin_count.
            UserAction action = new UserAction();
            action.setArticleId(articleId);
            action.setCommentId(0L);
            action.setUserId(payerId);
            action.setArticleUserId(authorId);
            action.setActionType(ActionTypeEnum.ARTICLE_COIN.getCode());
            action.setActionCount(count);
            action.setActionTime(LocalDateTime.now());
            if (userActionMapper.insert(action) != 1) {
                throw new BusinessException(409, "投币未成功，请重试");
            }
            articleMapper.changeCoinCount(articleId, count);
            int nextArticleCoins = safeCount(article.getCoinCount()) + count;

            // Optional simultaneous like inside the same article lock.
            boolean liked = hasLiked(articleId, payerId);
            boolean newlyLiked = false;
            int nextLikeCount = safeCount(article.getLikeCount());
            if (wantLike && !liked) {
                UserAction likeAction = new UserAction();
                likeAction.setArticleId(articleId);
                likeAction.setCommentId(0L);
                likeAction.setUserId(payerId);
                likeAction.setArticleUserId(authorId);
                likeAction.setActionType(ActionTypeEnum.ARTICLE_LIKE.getCode());
                likeAction.setActionCount(1);
                likeAction.setActionTime(LocalDateTime.now());
                if (userActionMapper.insert(likeAction) == 1) {
                    articleMapper.changeLikeCount(articleId, 1);
                    liked = true;
                    newlyLiked = true;
                    nextLikeCount += 1;
                }
            }

            // Reader growth-time bonus: +60s per coin, max 5 coins per Shanghai day (credited to purchased_millis so it never loops daily read tasks).
            int growthBonusSeconds = creditReaderGrowth(payerId, count, orderId);

            Map<String, Object> response = buildResponse(articleId, nextArticleCoins, count,
                    nextPayerBalance, liked, nextLikeCount, growthBonusSeconds, authorSettled, nextPending, false);
            return new TxOutcome(response, true, article, authorSettled, newlyLiked);
        });

        if (outcome != null && outcome.newlyApplied()) {
            articleIndexPublisher.publish(articleId, RabbitMqConstants.ACTION_COUNTS, RabbitMqConstants.ROUTING_KEY_UPDATE);
            notifyAuthor(outcome.article(), payerId, count, outcome.authorSettled());
        }
        return outcome == null ? Map.of() : outcome.response();
    }

    private int creditReaderGrowth(Long payerId, int coinCount, String orderId) {
        LocalDate today = Instant.now(clock).atZone(CoinTaskService.SHANGHAI).toLocalDate();
        Timestamp startAt = Timestamp.from(today.atStartOfDay(CoinTaskService.SHANGHAI).toInstant());
        Timestamp endAt = Timestamp.from(today.plusDays(1).atStartOfDay(CoinTaskService.SHANGHAI).toInstant());
        Long rewardedMillis = coinMapper.sumTodayCoinGrowthMillis(payerId, startAt, endAt);
        int rewardedCoins = (int) (rewardedMillis == null ? 0L : rewardedMillis / (GROWTH_SECONDS_PER_COIN * 1000L));
        int eligibleCoins = Math.max(0, Math.min(coinCount, MAX_DAILY_GROWTH_COINS - rewardedCoins));
        if (eligibleCoins <= 0) return 0;

        long bonusMillis = eligibleCoins * GROWTH_SECONDS_PER_COIN * 1000L;
        readingGrowthMapper.ensureProgress(payerId);
        Map<String, Object> progress = readingGrowthMapper.lockProgress(payerId);
        long purchased = Math.addExact(GrowthValues.number(progress, "purchased_millis"), bonusMillis);
        long total = Math.addExact(GrowthValues.number(progress, "total_millis"), purchased);
        int level = ReadingGrowthService.levelFor(total / 1000L, (int) GrowthValues.number(progress, "earned_level"),
                readingGrowthMapper.findRules());
        growthMapper.creditGrowth(purchased, level, payerId);
        coinMapper.insertGrowthReward(payerId, orderId, bonusMillis);
        return eligibleCoins * GROWTH_SECONDS_PER_COIN;
    }

    private void notifyAuthor(Article article, Long payerId, int count, int authorSettled) {
        if (payerId.equals(article.getUserId())) return;
        User sender = userMapper.selectById(payerId);
        String verb = authorSettled > 0
                ? "给你的文章投了 " + count + " 枚硬币（已满 5 枚自动结算 +" + authorSettled + " 币）"
                : "给你的文章投了 " + count + " 枚硬币";
        notificationService.send(NotificationMessage.builder()
                .userId(article.getUserId())
                .senderId(payerId)
                .senderNickname(sender != null ? sender.getNickName() : null)
                .senderAvatar(sender != null ? sender.getAvatar() : null)
                .type(NotificationTypeEnum.COIN.getCode())
                .articleId(article.getArticleId())
                .articleTitle(article.getTitle())
                .targetId(article.getArticleId())
                .content(verb)
                .build());
    }

    private UserAction findAction(Long articleId, Long userId, int actionType) {
        return userActionMapper.selectOne(new LambdaQueryWrapper<UserAction>()
                .eq(UserAction::getArticleId, articleId)
                .eq(UserAction::getCommentId, 0L)
                .eq(UserAction::getUserId, userId)
                .eq(UserAction::getActionType, actionType));
    }

    private int currentUserCoinCount(Long articleId, Long userId) {
        UserAction existing = findAction(articleId, userId, ActionTypeEnum.ARTICLE_COIN.getCode());
        return existing == null ? 0 : safeCount(existing.getActionCount());
    }

    private boolean hasLiked(Long articleId, Long userId) {
        return findAction(articleId, userId, ActionTypeEnum.ARTICLE_LIKE.getCode()) != null;
    }

    private Map<String, Object> buildResponse(Long articleId, int articleCoinCount, int userCoinedCount,
                                              int balance, boolean liked, int likeCount,
                                              int growthBonusSeconds, int authorSettledCoins,
                                              int authorPoolPending, boolean replayed) {
        Map<String, Object> map = new LinkedHashMap<>();
        map.put("articleId", String.valueOf(articleId));
        map.put("articleCoinCount", articleCoinCount);
        map.put("userCoinedCount", userCoinedCount);
        map.put("balance", balance);
        map.put("liked", liked);
        map.put("likeCount", likeCount);
        map.put("growthBonusSeconds", growthBonusSeconds);
        map.put("authorSettledCoins", authorSettledCoins);
        map.put("authorPoolPending", authorPoolPending);
        map.put("authorPoolTarget", AUTHOR_SETTLE_STEP);
        map.put("replayed", replayed);
        return map;
    }

    private static int safeCount(Integer value) {
        return value == null ? 0 : Math.max(0, value);
    }

    private static String shortTitle(String title) {
        if (title == null || title.isBlank()) return "无题";
        String clean = title.strip();
        return clean.length() <= 32 ? clean : clean.substring(0, 31) + "…";
    }
}
