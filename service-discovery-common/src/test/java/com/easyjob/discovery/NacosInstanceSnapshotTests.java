package com.easyjob.discovery;

import com.alibaba.nacos.api.exception.NacosException;
import com.alibaba.nacos.api.naming.NamingService;
import com.alibaba.nacos.api.naming.listener.EventListener;
import com.alibaba.nacos.api.naming.listener.NamingEvent;
import com.alibaba.nacos.api.naming.pojo.Instance;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;

import java.time.Duration;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicLong;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class NacosInstanceSnapshotTests {
    private static final String SERVICE = "easyjob-blog";
    private static final String GROUP = "EASYJOB";
    private final NamingService naming = mock(NamingService.class);
    private final AtomicLong clock = new AtomicLong();
    private final NacosInstanceSnapshot snapshot = new NacosInstanceSnapshot(() -> naming, SERVICE, GROUP, clock::get);

    @Test
    void failedSubscribeIsRecordedOnceAndStaleMembershipExpires() throws Exception {
        doThrow(new NacosException(500, "offline")).when(naming).subscribe(eq(SERVICE), eq(GROUP), any(EventListener.class));
        when(naming.selectInstances(SERVICE, GROUP, true, false))
                .thenReturn(List.of(peer()))
                .thenThrow(new NacosException(500, "offline"));

        snapshot.refresh();
        clock.set(Duration.ofSeconds(30).toNanos());
        snapshot.refresh();
        assertEquals(1, snapshot.healthyPeers().size());
        clock.incrementAndGet();
        assertEquals(List.of(), snapshot.healthyPeers());

        var listener = ArgumentCaptor.forClass(EventListener.class);
        verify(naming).subscribe(eq(SERVICE), eq(GROUP), listener.capture());
        doThrow(new IllegalStateException("closed")).when(naming).unsubscribe(SERVICE, GROUP, listener.getValue());
        snapshot.close();
        verify(naming).unsubscribe(SERVICE, GROUP, listener.getValue());
    }

    @Test
    void handlesIncompleteRecordsAndImmediatelyWithdrawsOnAnEmptyPush() throws Exception {
        snapshot.refresh();
        var listener = ArgumentCaptor.forClass(EventListener.class);
        verify(naming).subscribe(eq(SERVICE), eq(GROUP), listener.capture());

        Instance missingIp = peer();
        missingIp.setIp(null);
        Instance missingMetadata = peer();
        missingMetadata.setMetadata(null);
        Instance valid = peer();
        Map<String, String> metadata = new HashMap<>();
        metadata.put("rpc_port", "20881");
        metadata.put("missing", null);
        metadata.put(null, "ignored");
        valid.setMetadata(metadata);
        listener.getValue().onEvent(new NamingEvent(SERVICE, Arrays.asList(null, missingIp, missingMetadata, valid)));
        assertEquals(List.of(Map.of(), Map.of("rpc_port", "20881")),
                snapshot.healthyPeers().stream().map(NacosInstanceSnapshot.Peer::metadata).toList());

        listener.getValue().onEvent(new NamingEvent(SERVICE, null));
        assertEquals(2, snapshot.healthyPeers().size());
        listener.getValue().onEvent(new NamingEvent(SERVICE, List.of()));
        assertEquals(List.of(), snapshot.healthyPeers());
    }

    private static Instance peer() {
        Instance instance = new Instance();
        instance.setIp("127.0.0.1");
        instance.setPort(8080);
        return instance;
    }
}
