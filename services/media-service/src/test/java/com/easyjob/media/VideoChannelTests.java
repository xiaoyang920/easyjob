package com.easyjob.media;

import com.easyjob.media.mapper.MediaMapper;
import com.easyjob.media.model.ChannelVideo;
import com.easyjob.media.model.MediaItem;
import com.easyjob.media.service.MediaService.Publication;
import com.easyjob.media.service.impl.MediaServiceImpl;
import com.easyjob.media.service.VideoSearch;
import com.easyjob.media.service.MediaService.Decision;
import com.easyjob.media.storage.MediaStorage;
import java.awt.Color;
import java.awt.Graphics2D;
import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.LinkedHashMap;
import javax.imageio.ImageIO;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.web.server.ResponseStatusException;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class VideoChannelTests {
    private static final String ID = "a".repeat(32);
    private final MediaMapper mapper = mock(MediaMapper.class);
    private final MediaStorage storage = mock(MediaStorage.class);
    private final StringRedisTemplate redis = mock(StringRedisTemplate.class);
    private final VideoSearch search = mock(VideoSearch.class);
    private final MediaServiceImpl service = new MediaServiceImpl(mapper, storage, redis, search,
            mock(com.easyjob.media.service.VideoSubmissions.class), "local");

    @Test void publicPlaybackIsRecheckedForEachPart() throws Exception {
        MediaItem item = new MediaItem();
        item.id = ID;
        item.kind = "video";
        item.jobToken = "transcoded";
        item.hls = true;
        item.reviewStatus = "approved";
        when(mapper.playable(ID)).thenReturn(item);
        for (String part : new String[]{"cover", "stream", "master.m3u8", "v0.m3u8", "v0.ts"}) {
            item.publishedAt = 1L;
            assertTrue(service.playback(ID, null, part).key().startsWith(ID + "/transcoded/"));
            item.publishedAt = null;
            var denied = assertThrows(ResponseStatusException.class, () -> service.playback(ID, null, part));
            assertEquals(403, denied.getStatusCode().value());
        }
        item.kind = "audio";
        item.publishedAt = 1L;
        assertThrows(ResponseStatusException.class, () -> service.playback(ID, null, "stream"));
        verifyNoInteractions(redis);
    }

    @Test void onlyValidMetadataIsSentToAnOwnerScopedUpdate() {
        assertThrows(ResponseStatusException.class, () -> service.publish(7, ID, new Publication(" ", "教程", "")));
        assertThrows(ResponseStatusException.class, () -> service.publish(7, ID, new Publication("标题", "无效", "")));
        verifyNoInteractions(mapper);
        when(mapper.publication(7, ID, "标题", "教程", "简介")).thenReturn(1);
        service.publish(7, ID, new Publication(" 标题 ", "教程", "简介 "));
        assertEquals(404, assertThrows(ResponseStatusException.class,
                () -> service.publish(8, ID, new Publication("标题", "教程", "简介"))).getStatusCode().value());
        assertThrows(ResponseStatusException.class, () -> service.unpublish(8, ID));
        verify(mapper).publication(8, ID, null, null, null);
    }

    @Test void extraRowOnlyIndicatesAnotherPage() {
        var video = new ChannelVideo(ID, "标题", "教程", "", 1, 0, 20, true, "9007199254740993", null, null);
        assertEquals("/api/media/" + ID + "/content/cover", video.getCoverUrl());
        assertEquals("/api/media/" + ID + "/content/master.m3u8", video.getPlaybackUrl());
        assertEquals("/api/media/" + ID + "/content/stream", video.getStreamUrl());
        when(mapper.videos("标题", "教程", "popular", 20, 21, null, null, null)).thenReturn(Collections.nCopies(21, video));
        var page = service.videos(" 标题 ", "教程", "popular", 2, null, null);
        assertTrue(page.more());
        assertEquals(20, page.items().size());
        assertThrows(ResponseStatusException.class, () -> service.videos("", "", "latest", 0, null, null));
        assertThrows(ResponseStatusException.class, () -> service.videos("", "", "invalid", 1, null, null));
    }

    @Test void reviewChecksVersionAndRequiresRejectionReason() {
        assertThrows(ResponseStatusException.class, () -> service.decide(9, ID, new Decision(1, "reject", " ")));
        assertThrows(ResponseStatusException.class, () -> service.decide(9, ID, new Decision(0, "approve", "")));
        verifyNoInteractions(mapper);
        when(mapper.decide(9, ID, 1, "approve", "")).thenReturn(1,0);
        service.decide(9, ID, new Decision(1, "approve", null));
        assertEquals(409, assertThrows(ResponseStatusException.class,
                () -> service.decide(9, ID, new Decision(1, "approve", null))).getStatusCode().value());
    }

    @Test void staleIndexHitCannotExposePendingRevision() {
        var hit = java.util.Map.of(ID, 1L);
        when(search.query("测试", "", 7L, "relevance", 0, 21)).thenReturn(new VideoSearch.Matches(hit, 1, java.util.Map.of()));
        var page = service.videos("测试", "", "", 1, 7L, null);
        verify(mapper).videos("", "", "relevance", 0, 21, 7L, null, hit);
        assertTrue(page.items().isEmpty());
        assertEquals("mysql", page.source());
    }

    private ChannelVideo card(String id, String author) {
        return new ChannelVideo(id,"缓存","后端","",123,1,15,false,author,null,null);
    }

    @Test void recommendationsKeepTheLookaheadAndDoNotDropSameAuthorRows() {
        List<ChannelVideo> rows = java.util.stream.IntStream.range(0,21)
                .mapToObj(i -> card("%032x".formatted(i), i == 2 || i == 20 ? "8" : "7")).toList();
        var hits = new LinkedHashMap<String,Long>();
        rows.forEach(row -> hits.put(row.id(),3L));
        when(search.recommend("",null,0,21)).thenReturn(new VideoSearch.Matches(hits,0,Map.of()));
        when(mapper.videos("","","recommend",0,21,null,null,hits)).thenReturn(rows);
        var page = service.videos("","","",1,null,null);
        assertEquals("elasticsearch",page.source());
        assertTrue(page.more());
        assertNull(page.total());
        assertEquals(List.of(rows.get(0),rows.get(2),rows.get(1)),page.items().subList(0,3));
        assertEquals(20,page.items().stream().distinct().count());
        assertFalse(page.items().contains(rows.getLast()));
    }

    @Test void relatedRequiresPublicSeedAndRechecksAllRevisionsBeforeServing() {
        assertEquals(404,assertThrows(ResponseStatusException.class,
                () -> service.videos("","","",1,null,ID)).getStatusCode().value());
        verifyNoInteractions(search);
        var seed = card(ID,"7");
        var good = card("b".repeat(32),"8");
        var hits = Map.of(good.id(),2L,"c".repeat(32),3L);
        when(mapper.video(ID)).thenReturn(seed);
        when(search.recommend("教程",seed,20,21)).thenReturn(new VideoSearch.Matches(hits,0,Map.of()));
        when(mapper.videos("","教程","recommend",0,21,null,seed,hits)).thenReturn(List.of(good));
        when(mapper.videos("","教程","recommend",20,21,null,seed,null)).thenReturn(List.of(good));
        var page = service.videos("","教程","recommend",2,null,ID);
        assertEquals("mysql",page.source());
        assertEquals(List.of(good),page.items());
        verify(mapper).videos("","教程","recommend",0,21,null,seed,hits);
    }

    @Test void onlyUnscopedRecommendationFeedsUseEsAndEmptyOrUnavailableFallsBack() {
        service.videos("","","latest",1,null,null);
        service.videos("","","popular",1,null,null);
        service.videos("","","recommend",1,7L,null);
        verifyNoInteractions(search);
        when(search.recommend("",null,0,21)).thenReturn(null,new VideoSearch.Matches(Map.of(),0,Map.of()));
        for (int i=0; i<2; i++) assertEquals("mysql",service.videos("","","",1,null,null).source());
        verify(mapper,times(2)).videos("","","recommend",0,21,null,null,null);
    }

    @Test void pendingAndPublicCoversAreImmutable() {
        var item = new MediaItem();
        when(mapper.find(7, ID, true)).thenReturn(item);
        for (String status : java.util.List.of("pending","approved")) {
            item.reviewStatus = status;
            if (status.equals("approved")) item.publishedAt = 1L;
            assertEquals(409, assertThrows(ResponseStatusException.class,
                    () -> service.updateCover(7, ID, new byte[]{1}, 0)).getStatusCode().value());
        }
        verifyNoInteractions(storage);
    }

    @Test void ownerCanUpdateCoverWithSanitizedResizedJpeg() throws Exception {
        MediaItem item = new MediaItem();
        item.id = ID;
        item.kind = "video";
        item.status = "ready";
        item.jobToken = "transcoded";
        when(mapper.find(7L, ID, true)).thenReturn(item);

        BufferedImage img = new BufferedImage(1600, 900, BufferedImage.TYPE_INT_ARGB);
        Graphics2D g = img.createGraphics();
        g.setColor(new Color(40, 120, 220, 200));
        g.fillRect(0, 0, 1600, 900);
        g.dispose();
        ByteArrayOutputStream png = new ByteArrayOutputStream();
        ImageIO.write(img, "png", png);

        when(mapper.coverChanged(7L, ID)).thenReturn(1);
        service.updateCover(7L, ID, png.toByteArray(), 0);

        ArgumentCaptor<InputStream> streamCaptor = ArgumentCaptor.forClass(InputStream.class);
        ArgumentCaptor<Long> sizeCaptor = ArgumentCaptor.forClass(Long.class);
        verify(storage).put(eq(ID + "/transcoded/cover.jpg"), streamCaptor.capture(), sizeCaptor.capture());
        byte[] saved = streamCaptor.getValue().readAllBytes();
        assertEquals(saved.length, sizeCaptor.getValue());
        BufferedImage decoded = ImageIO.read(new ByteArrayInputStream(saved));
        assertNotNull(decoded);
        assertEquals(1280, decoded.getWidth());
        assertEquals(720, decoded.getHeight());

        // Invalid payload, non-video, and non-owner are rejected
        assertEquals(422, assertThrows(ResponseStatusException.class,
                () -> service.updateCover(7L, ID, "not-an-image".getBytes(), 0)).getStatusCode().value());
        assertEquals(404, assertThrows(ResponseStatusException.class,
                () -> service.updateCover(8L, ID, png.toByteArray(), 0)).getStatusCode().value());
        item.kind = "audio";
        assertEquals(409, assertThrows(ResponseStatusException.class,
                () -> service.updateCover(7L, ID, png.toByteArray(), 0)).getStatusCode().value());
    }
}
