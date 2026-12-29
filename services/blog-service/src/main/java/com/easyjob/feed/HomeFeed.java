package com.easyjob.feed;

import com.easyjob.exception.BusinessException;
import com.easyjob.service.ArticleAccessService;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;
import java.time.Instant;
import java.util.*;

@Service
@RequiredArgsConstructor
class HomeFeed {
    private final FeedRecall recall;
    private final FeedProfile profile;
    private final FeedStore store;
    private final ArticleAccessService access;
    record Page(List<FeedRanker.Entry> items, int page, int size, boolean more, Map<String,String> sources) {}

    Page page(Long uid, String type, int page, int size) {
        var kinds = switch (type) {
            case "all" -> List.of("article","video");
            case "article", "video" -> List.of(type);
            default -> throw new BusinessException(400,"推荐类型无效");
        };
        if (page < 1 || page > 1000 || size < 1 || size > 50) throw new BusinessException(400,"推荐分页无效");
        long now = Instant.now().getEpochSecond();
        var signals = profile.load(uid,now);
        var reader = kinds.contains("article") ? access.reader(uid) : new ArticleAccessService.Reader(0,false);
        var candidates = recall.retrieve(kinds,signals.ranker().keywords(),now);
        var sources = new LinkedHashMap<String,String>();
        var cards = new ArrayList<FeedRanker.Card>();
        for (String kind : kinds) {
            var hits = candidates.get(kind);
            var rows = store.load(kind,uid,reader,signals.seenVideos(),hits);
            boolean usedEs = hits != null;
            // Replace a stale or filtered shortlist from the same public SQL projection.
            if (usedEs && rows.size() < hits.size() && rows.size() < 50) {
                rows = store.load(kind,uid,reader,signals.seenVideos(),null);
                usedEs = false;
            }
            cards.addAll(rows);
            sources.put(kind,usedEs ? "elasticsearch" : "mysql");
        }
        var ranked = signals.ranker().rank(cards,now / 3600 * 3600);
        int start = Math.min((page-1)*size,ranked.size());
        int end = Math.min(start+size,ranked.size());
        return new Page(ranked.subList(start,end),page,size,end < ranked.size(),sources);
    }
}
