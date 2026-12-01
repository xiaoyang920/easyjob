package com.easyjob.controller;

import com.easyjob.coin.CoinTaskService;
import com.easyjob.service.ReadingGrowthService;
import com.easyjob.utils.UserContext;
import com.easyjob.vo.ResponseVO;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.web.bind.annotation.*;

import java.util.LinkedHashMap;
import java.util.Map;

@RestController
@RequestMapping("/api/reading")
public class ReadingController {
    private static final Logger log = LoggerFactory.getLogger(ReadingController.class);
    private final ReadingGrowthService growth;
    private final CoinTaskService coinTaskService;

    @Autowired
    public ReadingController(ReadingGrowthService growth, ObjectProvider<CoinTaskService> coinTaskProvider) {
        this(growth, coinTaskProvider.getIfAvailable());
    }

    public ReadingController(ReadingGrowthService growth, CoinTaskService coinTaskService) {
        this.growth = growth;
        this.coinTaskService = coinTaskService;
    }

    public record Start(Long articleId, boolean active) {}
    public record Beat(String sessionId, long sequence, boolean active) {}

    @GetMapping("/me")
    public ResponseVO<?> me() {
        return ResponseVO.success(growth.summary(UserContext.getUserId()));
    }

    @PostMapping("/sessions")
    public ResponseVO<?> start(@RequestBody Start request) {
        return ResponseVO.success(growth.start(request.articleId(), UserContext.getUserId(), request.active()));
    }

    @PostMapping("/heartbeat")
    public ResponseVO<?> beat(@RequestBody Beat request) {
        Long userId = UserContext.getUserId();
        var heartbeat = growth.heartbeat(userId, request.sessionId(), request.sequence(), request.active());
        Map<String, Object> result = heartbeat.progress();
        if (coinTaskService != null && userId != null) {
            try {
                if (coinTaskService.isAutoCheckinEligible(userId, heartbeat.readDay())) {
                    Map<String, Object> checkin = coinTaskService.checkinForReadingDay(userId, heartbeat.readDay());
                    boolean already = Boolean.TRUE.equals(checkin.get("alreadyCheckedIn"));
                    int reward = checkin.get("rewardCoins") instanceof Number n ? n.intValue() : 0;
                    if (!already && reward > 0) {
                        Map<String, Object> enriched = new LinkedHashMap<>(result);
                        enriched.put("autoCheckin", checkin);
                        return ResponseVO.success(enriched);
                    }
                }
            } catch (Exception e) {
                log.warn("自动签到跳过，已记录的阅读时长不受影响: userId={}", userId, e);
            }
        }
        return ResponseVO.success(result);
    }
}
