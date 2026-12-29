package com.easyjob.feed;

import com.easyjob.service.ArticlePreferenceService;
import java.util.*;
import java.util.regex.Pattern;

/** Both formats use the same bounded features. Raw ES scores from different indexes are not comparable. */
final class FeedRanker {
    record Card(String kind, String id, String authorId, String title, List<String> tags, long published,
                long views, long likes, long collects, long comments, boolean seen, Map<String,Object> fields) {}
    record Entry(String kind, String id, String reason, Map<String,Object> item) {}
    record Ranked(Card card, double score, String reason) {}

    private static final Comparator<Ranked> ORDER = Comparator.comparingDouble(Ranked::score).reversed()
            .thenComparing(r -> r.card.published, Comparator.reverseOrder())
            .thenComparing(r -> r.card.kind).thenComparing(r -> r.card.id);

    private final Map<String,Pattern> terms = new LinkedHashMap<>();
    private final int explicitCount;

    FeedRanker(Collection<String> explicit, Collection<String> learned) {
        explicit.forEach(this::add);
        explicitCount = terms.size();
        learned.forEach(this::add);
    }

    private void add(String raw) {
        String term = raw.strip().toLowerCase(Locale.ROOT);
        if (!term.isEmpty() && term.length() <= 100)
            terms.computeIfAbsent(term, t -> Pattern.compile(ArticlePreferenceService.titlePattern(t)));
    }

    Set<String> keywords() { return terms.keySet(); }

    Ranked score(Card card, long now) {
        String title = card.title.toLowerCase(Locale.ROOT);
        int i = 0, learned = 0;
        boolean explicit = false;
        for (var term : terms.entrySet()) {
            boolean selected = i++ < explicitCount;
            if (term.getValue().matcher(title).find() || card.tags.stream().anyMatch(term.getKey()::equalsIgnoreCase)) {
                if (selected) explicit = true;
                else learned++;
            }
        }
        double affinity = (explicit ? 3 : 0) + Math.min(6, 3 * learned);
        double days = Math.max(0, now - card.published) / 86400.0;
        double popularity = Math.min(6, 0.7 * Math.log1p(card.views) + 2 * Math.log1p(card.likes)
                + 3 * Math.log1p(card.collects) + 1.5 * Math.log1p(card.comments));
        double fresh = 3 * Math.pow(0.5, Math.pow(days / 7, 2));
        double score = (affinity + popularity + fresh) * (card.seen ? 0.35 : 1);
        String reason = explicit ? "与你关注的领域相关" : learned > 0 ? "与你近期阅读、观看或互动相关"
                : days < 3 ? "近期发布" : "社区推荐";
        return new Ranked(card, score, reason);
    }

    // Rank the full pool before slicing. Look ahead at most five places to limit relevance loss.
    List<Entry> rank(List<Card> cards, long now) {
        List<Ranked> pool = new ArrayList<>();
        var ids = new HashSet<String>();
        for (var card : cards) if (ids.add(card.kind + ":" + card.id)) pool.add(score(card, now));
        pool.sort(ORDER);
        List<Entry> out = new ArrayList<>();
        Card last = null, previous = null;
        while (!pool.isEmpty()) {
            int pick = 0, best = Integer.MAX_VALUE;
            for (int i = 0; i < Math.min(5, pool.size()); i++) {
                Card c = pool.get(i).card;
                int penalty = last != null && last.authorId.equals(c.authorId) ? 2 : 0;
                if (previous != null && previous.kind.equals(c.kind) && last.kind.equals(c.kind)) penalty++;
                if (penalty < best) { best = penalty; pick = i; }
                if (best == 0) break;
            }
            Ranked chosen = pool.remove(pick);
            previous = last;
            last = chosen.card;
            out.add(new Entry(last.kind, last.id, chosen.reason, last.fields));
        }
        return out;
    }
}
