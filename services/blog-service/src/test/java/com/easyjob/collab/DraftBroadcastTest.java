package com.easyjob.collab;

import org.junit.jupiter.api.Test;
import java.util.List;
import java.util.concurrent.*;
import static org.junit.jupiter.api.Assertions.*;

class DraftBroadcastTest {
    @Test void versionedWakeSkipsDeliveredRepliesButNeverMasksAccessChanges() {
        var first=new DraftSocket.Wake("",40);
        var merged=first.merge(new DraftSocket.Wake("",32));
        assertTrue(merged.needed("c",39));
        assertFalse(merged.needed("c",40));
        assertFalse(merged.needed("c",44));
        var access=new DraftSocket.Wake("",-1);
        assertTrue(merged.merge(access).needed("c",44));
        assertTrue(access.merge(merged).needed("c",44));
        assertFalse(new DraftSocket.Wake("c",-1).needed("c",0));
    }

    @Test void slowPublishDoesNotBlockOffersOrOtherChannels() throws Exception {
        var entered=new CountDownLatch(1);
        var resume=new CountDownLatch(1);
        var sent=new LinkedBlockingQueue<String>();
        var changes=new LinkedBlockingQueue<String>();
        try (var cursor=new DraftBroadcast("test-cursor",2,frame->{
            if (frame.equals("blocked")) {
                entered.countDown();
                try { resume.await(3,TimeUnit.SECONDS); }
                catch (InterruptedException ex) { Thread.currentThread().interrupt(); }
            }
            sent.add(frame);
        }); var change=new DraftBroadcast("test-change",2,changes::add)) {
            cursor.offer("a","blocked");
            assertTrue(entered.await(2,TimeUnit.SECONDS));
            cursor.offer("a","old");
            cursor.offer("b","evict");
            cursor.offer("a","latest");
            cursor.offer("c","other");
            change.offer("room","changed");
            assertEquals("changed",changes.poll(2,TimeUnit.SECONDS));
            assertTrue(sent.isEmpty());
            resume.countDown();
            for (String expected:List.of("blocked","latest","other"))
                assertEquals(expected,sent.poll(2,TimeUnit.SECONDS));
            assertTrue(sent.isEmpty());
        } finally {
            resume.countDown();
        }
    }
}
