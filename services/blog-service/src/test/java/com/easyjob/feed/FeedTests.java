package com.easyjob.feed;

import com.easyjob.exception.BusinessException;
import com.easyjob.service.ArticleAccessService;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class FeedTests {
    private FeedRanker.Card card(String kind, String id, String owner, String title, boolean seen) {
        return new FeedRanker.Card(kind,id,owner,title,List.of(),1000,100,0,0,0,seen,Map.of());
    }

    @Test void sharedSignalsAndWordBoundaries() {
        var ranker = new FeedRanker(List.of("Java"),List.of("Redis","redis"));
        var article = card("article","1","1","Redis 教程",false);
        var video = card("video","2","2","Redis 锁",false);
        var neutral = card("article","3","3","JavaScript",false);
        assertEquals(ranker.score(article,1000).score(),ranker.score(video,1000).score());
        assertEquals(3,ranker.score(video,1000).score()-ranker.score(neutral,1000).score(),1e-8);
        assertEquals(ranker.score(video,1000).score(),ranker.score(card("video","4","4","Java进阶",false),1000).score());
        assertEquals(0.35 * ranker.score(article,1000).score(),
                ranker.score(card("article","1","1","Redis 教程",true),1000).score(),1e-8);
    }

    @Test void diversifyAcrossFormatsAndAuthorsWithoutLoss() {
        var ranker = new FeedRanker(List.of(),List.of());
        var a = card("article","1","1","a",false);
        var rows = ranker.rank(List.of(a,a,card("article","2","1","b",false),
                card("article","3","2","c",false),card("video","4","3","d",false)),1000);
        assertEquals(List.of("1","3","4","2"),rows.stream().map(FeedRanker.Entry::id).toList());
    }

    @Test void partialMalformedAndTimedOutHitsNeverCountAsValid() throws Exception {
        var json = new ObjectMapper();
        for (String flag : List.of("\"timed_out\":true","\"_shards\":{\"failed\":1}","\"error\":{}")) {
            assertTrue(FeedRecall.parse(json.readTree("{"+flag+",\"hits\":{\"hits\":[{\"_id\":\"1\"}]}}"),false).isEmpty());
        }
        assertTrue(FeedRecall.parse(json.readTree("""
                {"hits":{"hits":[{"_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}]}}
                """),true).isEmpty());
    }

    @Test void invalidRequestsDoNotRunRecall() {
        var feed = new HomeFeed(null,null,null,null);
        assertThrows(BusinessException.class,() -> feed.page(null,"all",0,1));
        assertThrows(BusinessException.class,() -> feed.page(null,"all",1,51));
        assertThrows(BusinessException.class,() -> feed.page(null,"private",1,12));
    }

    @Test void oneUnavailableIndexDoesNotInvalidateTheOther() {
        var recall = mock(FeedRecall.class);
        var profile = mock(FeedProfile.class);
        var store = mock(FeedStore.class);
        var access = mock(ArticleAccessService.class);
        when(profile.load(isNull(),anyLong())).thenReturn(new FeedProfile.Signals(new FeedRanker(List.of(),List.of()),Set.of()));
        when(recall.retrieve(anyList(),anySet(),anyLong())).thenReturn(Map.of("article",Map.of("1",0L)));
        when(store.load(eq("article"),isNull(),any(),anySet(),anyMap())).thenReturn(List.of(card("article","1","1","a",false)));
        when(store.load(eq("video"),isNull(),any(),anySet(),isNull())).thenReturn(List.of(card("video","2","2","b",false)));
        var feed = new HomeFeed(recall,profile,store,access);
        var one = feed.page(null,"all",1,1);
        var two = feed.page(null,"all",2,1);
        assertEquals(Map.of("article","elasticsearch","video","mysql"),one.sources());
        assertTrue(one.more());
        assertFalse(two.more());
        assertNotEquals(one.items().getFirst().id(),two.items().getFirst().id());
    }
}
