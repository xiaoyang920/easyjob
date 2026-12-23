package com.easyjob.agent.service;

import com.easyjob.dto.UserUpdateDTO;
import com.easyjob.exception.BusinessException;
import com.easyjob.mapper.AgentRunMapper;
import com.easyjob.mapper.AccountActionMapper;
import com.easyjob.rpc.v1.ApprovedAccountAction;
import com.easyjob.service.NotificationService;
import com.easyjob.service.SpaceCustomizationService;
import com.easyjob.service.UserActionService;
import com.easyjob.service.UserService;
import com.easyjob.utils.UserContext;
import com.easyjob.vo.DecorationSpec;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;

@Service
@RequiredArgsConstructor
public class AgentAccountService {
    private final AgentRunMapper runs;
    private final AccountActionMapper actions;
    private final UserActionService interactions;
    private final UserService users;
    private final NotificationService notifications;
    private final SpaceCustomizationService space;
    private final ObjectMapper json;

    public List<Map<String, Object>> decorations(long uid) {
        var catalog = space.catalog(uid);
        var owned = new HashSet<>(catalog.ownedArtworks());
        return catalog.artworks().stream().filter(a -> owned.contains(a.artworkId())).map(a -> {
            var worn = catalog.appearance().equippedArtworks().get(a.slot());
            var slot = DecorationSpec.SPEC.slots().get(a.slot());
            return Map.<String, Object>of("artwork_id", a.artworkId(), "slot", a.slot(), "name", a.name(),
                    "wearable", slot != null && slot.wearable(), "equipped", worn != null && a.artworkId().equals(worn.artworkId()));
        }).toList();
    }

    // Consume the single-use permit and change business state in the same transaction.
    @Transactional(isolation = Isolation.READ_COMMITTED)
    public Map<String, Boolean> apply(long uid, ApprovedAccountAction request) {
        if (!request.getApprovalId().matches("[a-f0-9]{64}") || request.getRunId().isBlank()
                || request.getExecutionToken().isBlank() || request.getBody().length() > 8192) throw invalid();
        JsonNode body;
        String hash;
        try {
            body = json.readTree(request.getBody());
            hash = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(request.getBody().getBytes(StandardCharsets.UTF_8)));
        } catch (Exception ex) { throw invalid(); }
        if (body == null || !body.isArray() || body.size() != 2 || !body.get(1).isObject()) throw invalid();
        verifyPermit(uid, request, hash);
        try {
            actions.record(request.getRunId(), uid, request.getApprovalId(), hash);
        } catch (org.springframework.dao.DuplicateKeyException ex) {
            throw new BusinessException(409, "本轮操作已处理");
        }
        JsonNode args = body.get(1);
        Long previous = UserContext.getUserId();
        UserContext.setUserId(uid);
        try {
            switch (body.get(0).asText()) {
                case "set_favorite" -> interactions.collect(id(args, "article_id"), active(args));
                case "set_follow" -> {
                    long author = id(args, "author_id");
                    if (uid == author) throw invalid();
                    if (active(args)) users.follow(author);
                    else users.unfollow(author);
                }
                case "mark_notification_read" -> {
                    long notice = id(args, "notification_id");
                    if (actions.lockNotice(uid, notice) == null) throw new BusinessException(404, "通知不存在");
                    notifications.markAsRead(notice, uid);
                }
                case "update_profile" -> updateProfile(args);
                case "wear_decoration" -> {
                    if (!args.has("artwork_id") || !args.path("slot").isTextual()) throw invalid();
                    space.wearArtwork(uid, args.get("slot").textValue(),
                            args.get("artwork_id").isNull() ? null : text(args, "artwork_id", 40));
                }
                default -> throw invalid();
            }
            return Map.of("applied", true);
        } finally {
            if (previous == null) UserContext.clear();
            else UserContext.setUserId(previous);
        }
    }

    private void verifyPermit(long uid, ApprovedAccountAction request, String hash) {
        var actor = request.getIdentity();
        long now = java.time.Instant.now().getEpochSecond();
        if (actor.getUserId() != uid || request.getExpires() <= now || request.getExpires() > now + 35
                || !request.getSignature().matches("[a-f0-9]{64}")) throw invalid();
        // BlogRpcProvider has already verified the service key and live user session.
        String payload = String.join("\n", "account-v1", Long.toString(uid), actor.getAuthSessionId(),
                Long.toString(actor.getAuthVersion()), request.getRunId(), request.getExecutionToken(),
                request.getApprovalId(), Long.toString(request.getExpires()), hash);
        try {
            var mac = javax.crypto.Mac.getInstance("HmacSHA256");
            mac.init(new javax.crypto.spec.SecretKeySpec(actor.getServiceKeyBytes().toByteArray(), "HmacSHA256"));
            if (!MessageDigest.isEqual(mac.doFinal(payload.getBytes(StandardCharsets.UTF_8)),
                    HexFormat.of().parseHex(request.getSignature()))) throw invalid();
        } catch (java.security.GeneralSecurityException ex) { throw invalid(); }
        var rows = runs.findExecutingRun(request.getRunId(), uid, request.getExecutionToken());
        if (rows.size() != 1 || !actor.getAuthSessionId().equals(rows.getFirst().get("auth_sid"))
                || !(rows.getFirst().get("auth_version") instanceof Number version)
                || version.longValue() != actor.getAuthVersion())
            throw new BusinessException(403, "运行授权已失效");
    }

    private void updateProfile(JsonNode args) {
        var dto = new UserUpdateDTO();
        if (args.isEmpty()) throw invalid();
        args.fieldNames().forEachRemaining(key -> {
            switch (key) {
                case "nickname" -> {
                    dto.setNickName(text(args, key, 20));
                    if (!dto.isNickNameValid()) throw invalid();
                }
                case "introduction" -> dto.setPersonIntroduction(text(args, key, 500));
                case "school" -> dto.setSchool(text(args, key, 100));
                case "notice" -> dto.setNoticeInfo(text(args, key, 500));
                default -> throw invalid();
            }
        });
        users.updateUserSpaceInfo(dto);
    }

    private static String text(JsonNode args, String field, int max) {
        String value = args.path(field).textValue();
        if (value == null || value.length() > max) throw invalid();
        return value;
    }

    private static long id(JsonNode args, String field) {
        JsonNode value = args.path(field);
        if (!value.isIntegralNumber() || !value.canConvertToLong() || value.longValue() <= 0) throw invalid();
        return value.longValue();
    }

    private static boolean active(JsonNode args) {
        if (!args.path("active").isBoolean()) throw invalid();
        return args.get("active").booleanValue();
    }

    private static BusinessException invalid() { return new BusinessException(400, "账号操作参数无效"); }
}
