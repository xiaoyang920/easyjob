package com.easyjob.agent.service;

import com.easyjob.mapper.AgentBlogQueryMapper;
import com.easyjob.collab.DraftCollabStore;
import com.easyjob.rpc.v1.BlogQuery;
import com.easyjob.rpc.v1.FavoritesRequest;
import com.easyjob.rpc.v1.OrdersRequest;
import com.easyjob.rpc.v1.NotificationsRequest;
import com.easyjob.enums.NotificationTypeEnum;
import org.springframework.transaction.annotation.Isolation;
import com.easyjob.agent.rpc.RpcValues;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.http.HttpStatus;
import java.util.*;
import java.util.List;
import java.util.Map;

@Service
public class AgentBlogQueryService {
    private final AgentBlogQueryMapper store;
    private final Optional<DraftCollabStore> collab;
    public AgentBlogQueryService(AgentBlogQueryMapper store) { this(store, Optional.empty()); }
    @org.springframework.beans.factory.annotation.Autowired
    public AgentBlogQueryService(AgentBlogQueryMapper store, Optional<DraftCollabStore> collab) {
        this.store=store;
        this.collab=collab;
    }

    private static int offset(long uid, int page, int limit) {
        if (uid <= 0 || page < 1 || page > 10000 || limit < 1 || limit > 20)
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        return (page - 1) * limit;
    }

    private static Map<String,Object> page(List<Map<String,Object>> rows, int page, int limit) {
        return Map.of("page", page, "limit", limit, "has_more", rows.size() > limit && page < 10000,
                "items", rows.subList(0, Math.min(rows.size(), limit)));
    }

    @Transactional(readOnly=true)
    public Map<String,Object> orders(long uid, OrdersRequest request) {
        int limit = request.getLimit();
        int start = offset(uid, request.getPage(), limit);
        if (!Set.of("all", "growth", "decoration").contains(request.getCategory())
                || !Set.of("ALL", "PAID", "PENDING", "CLOSED", "REJECTED").contains(request.getState())
                || !request.getOrderId().matches("[a-zA-Z0-9_-]{0,36}"))
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        var rows = store.accountOrders(uid, request.getCategory(), request.getState(),
                request.getOrderId(), limit + 1, start);
        return page(rows, request.getPage(), limit);
    }

    @Transactional(readOnly=true)
    public Map<String,Object> coins(long uid) {
        Integer balance = store.coinBalance(uid);
        if (balance == null) throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        return Map.of("balance", balance);
    }

    @Transactional(readOnly=true, isolation=Isolation.REPEATABLE_READ)
    public Map<String,Object> notifications(long uid, NotificationsRequest request) {
        int type = request.getNotificationType(), limit = request.getLimit();
        int start = offset(uid, request.getPage(), limit);
        if (type < 0 || type > 8) throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        var rows = store.accountNotifications(uid, request.getUnreadOnly(), type, limit + 1, start);
        for (var row : rows) {
            int code = ((Number)row.get("type")).intValue();
            for (var kind : NotificationTypeEnum.values())
                if (kind.getCode() == code) row.put("typeName", kind.getDesc());
        }
        var result = new LinkedHashMap<>(page(rows, request.getPage(), limit));
        result.put("total_unread", store.unreadCount(uid));
        return result;
    }

    @Transactional(readOnly=true, isolation=Isolation.REPEATABLE_READ)
    public Map<String,Object> favorites(long uid, FavoritesRequest request) {
        int page = request.getPage(), limit = request.getLimit();
        int start = offset(uid, page, limit);
        if (request.getCachedIdsCount() > limit + 1
                || request.getCachedIdsList().stream().anyMatch(id -> id <= 0)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        }
        long revision = store.favoriteRevision(uid);
        boolean hit = request.hasCachedRevision() && request.getCachedRevision() == revision;
        List<Long> ids = hit ? request.getCachedIdsList() : store.favoriteIds(uid, limit + 1, start);
        // Redis holds only the ordered relationship IDs. Never trust it for title or visibility.
        List<?> articles = ids.isEmpty() ? List.of()
                : store.favoriteArticles(uid, ids.subList(0, Math.min(limit, ids.size())));
        return Map.of("revision", revision, "ids", ids, "items", articles, "accepted", hit);
    }

    public Object read(BlogQuery q) {
        if(q.getIdsCount()>128 || q.getNamesCount()>100 || q.getName().length()>200 || q.getNamesList().stream().anyMatch(s->s.length()>200)
            || q.getLimit()<0 || q.getLimit()>100 || q.getPage()<0 || q.getPage()>10000
            || q.getIdsList().stream().anyMatch(id->id<=0)) throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        int limit=q.getLimit()==0?20:q.getLimit();
        return switch(q.getKind()) {
            case "article_detail_version", "public_profile_version" -> {
                if (q.getTargetId() <= 0) throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
                String version = q.getKind().equals("article_detail_version") ? store.articleDetailVersion(q.getTargetId())
                        : store.publicProfileVersion(q.getTargetId());
                yield version == null ? "" : version;
            }
            case "article_detail", "public_profile" -> {
                if (q.getTargetId() <= 0) throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
                var row = q.getKind().equals("article_detail") ? store.articleDetail(q.getTargetId())
                        : store.publicProfile(q.getTargetId());
                yield row == null ? Map.of("available", false) : Map.of("available", true, "item", row);
            }
            case "collab_selection" -> Map.of("allowed", q.getNamesCount()==1 && collab.isPresent()
                    && collab.get().canAssist(q.getIdentity().getUserId(), q.getName(), q.getCursor(), q.getNames(0)));
            case "writing_metadata" -> q.getIdsCount()==0?List.of():store.writingMetadata(q.getIdentity().getUserId(),q.getIdsList());
            case "user_sources" -> q.getIdsCount()==0?List.of():store.userSources(q.getIdsList());
            case "published_versions" -> q.getIdsCount()==0?List.of():store.publishedVersions(q.getIdsList());
            case "published" -> q.getIdsCount()==0?List.of():store.published(q.getIdsList());
            case "tags" -> q.getNamesCount()==0?List.of():store.tags(q.getNamesList());
            case "categories" -> q.getNamesCount()==0?List.of():store.categories(q.getNamesList());
            case "authors" -> q.getName().isBlank()?List.of():store.authors(q.getName());
            case "user_articles" -> store.userArticles(q.getTargetId(),limit,(Math.max(1,q.getPage())-1)*limit);
            case "comments" -> store.comments(q.getTargetId(),limit);
            case "trending" -> store.trending(limit);
            default -> throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        };
    }
    @Transactional(timeout=20)
    public Object maintenance(BlogQuery q) {
        return switch(q.getKind()) {
            case "article_scan" -> store.scan(Math.max(0,q.getCursor()));
            case "article_lookup" -> store.article(q.getTargetId());
            case "article_repair" -> repair(q);
            case "metrics" -> Map.of("article_jobs",store.jobCounts(),"article_oldest_pending_seconds",store.oldestJob());
            case "cleanup" -> {
                int jobs=store.cleanJobs();List<String> ids=store.oldSessions();
                int sessions=ids.isEmpty()?0:store.cleanSessions(ids);int reads=store.cleanReads();
                yield Map.of("jobs",jobs,"sessions",sessions,"reads",reads);
            }
            default -> throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        };
    }
    private boolean repair(BlogQuery q) {
        if(q.getTargetId()<=0) throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        Map<String, Object> current=store.lockArticle(q.getTargetId());
        @SuppressWarnings("unchecked") Map<String, Object> prior=(Map<String,Object>)RpcValues.decode(com.easyjob.rpc.v1.Value.newBuilder().setObject(q.getExpected()).build());
        if(!prior.isEmpty()) {
            if(current==null) return false;
            for(String k:List.of("content","title","tags","category_id","user_id","status","deleted","required_level","update_time"))
                if(!normal(current.get(k)).equals(normal(prior.get(k)))) return false;
        } else if(current!=null && "1".equals(normal(current.get("status"))) && "0".equals(normal(current.get("deleted")))) return false;
        if(q.getName().equals("view_count") && current!=null) {
            store.repairViews(q.getTargetId(),((Number)current.get("view_count")).longValue());return true;
        }
        if(store.activeJobs(q.getTargetId())>0) return false;
        store.repair(q.getTargetId(),UUID.randomUUID().toString());return true;
    }
    private static String normal(Object v) {
        if(v==null) return "";
        if(v instanceof java.sql.Timestamp t) return t.toLocalDateTime().toString();
        if(v instanceof java.time.LocalDateTime t) return t.toString();
        String s=v.toString();
        if(s.matches("\\d{4}-\\d{2}-\\d{2}[ T].*")) {
            try { return java.time.LocalDateTime.parse(s.replace(' ','T')).toString(); } catch(Exception ignored) {}
        }
        return s;
    }
}
