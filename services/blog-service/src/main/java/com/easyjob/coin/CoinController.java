package com.easyjob.coin;

import com.easyjob.utils.UserContext;
import com.easyjob.vo.ResponseVO;
import org.springframework.web.bind.annotation.*;

import java.util.UUID;

@RestController
@RequestMapping("/api/coins")
public class CoinController {
    private final CoinTaskService taskService;
    private final CoinAccountService accountService;
    private final ArticleCoinService articleCoinService;

    public CoinController(CoinTaskService taskService,
                          CoinAccountService accountService,
                          ArticleCoinService articleCoinService) {
        this.taskService = taskService;
        this.accountService = accountService;
        this.articleCoinService = articleCoinService;
    }

    public record CoinArticleRequest(Integer count, Boolean alsoLike, UUID requestId) {}

    @GetMapping("/summary")
    public ResponseVO<?> summary() {
        return ResponseVO.success(taskService.summary(UserContext.getUserId()));
    }

    @PostMapping("/checkin")
    public ResponseVO<?> checkin() {
        return ResponseVO.success(taskService.checkin(UserContext.getUserId()));
    }

    @PostMapping("/tasks/{taskCode}/claim")
    public ResponseVO<?> claimTask(@PathVariable String taskCode) {
        return ResponseVO.success(taskService.claimTask(UserContext.getUserId(), taskCode));
    }

    @GetMapping("/ledger")
    public ResponseVO<?> ledger(@RequestParam(defaultValue = "1") int page,
                                @RequestParam(defaultValue = "20") int size,
                                @RequestParam(defaultValue = "ALL") String direction) {
        return ResponseVO.success(accountService.ledger(UserContext.getUserId(), page, size, direction));
    }

    @PostMapping("/articles/{articleId}")
    public ResponseVO<?> coinArticle(@PathVariable Long articleId, @RequestBody CoinArticleRequest body) {
        return ResponseVO.success(articleCoinService.coinArticle(
                UserContext.getUserId(),
                articleId,
                body == null ? null : body.count(),
                body == null ? null : body.alsoLike(),
                body == null ? null : body.requestId()));
    }
}
