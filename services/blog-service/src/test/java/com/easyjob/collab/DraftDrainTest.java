package com.easyjob.collab;

import com.easyjob.exception.BusinessException;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.*;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class DraftDrainTest {
    final DraftDrain drain = new DraftDrain();
    final ObjectMapper json = new ObjectMapper();
    final Set<Long> writers = Set.of(1L, 2L);
    final List<String> events = new ArrayList<>();

    private void attach(String key, long user, DraftDrain.Sender onDrain) {
        drain.attach(key,new DraftDrain.Tab("room",user,message->{
            var event=json.readTree(message);
            events.add(key+":"+event.path("type").asText());
            if ("drain".equals(event.path("type").asText())) onDrain.send(event.path("nonce").asText());
        }));
    }
    private void ack(String key,String nonce,boolean ok) {
        drain.acknowledge("room",key,json.createObjectNode().put("nonce",nonce)
                .put("version",7).put("hash","hash").put("ok",ok));
    }
    private void run(Runnable work) {
        drain.run("room",writers,7,"hash",work);
    }

    @Test void burstWindowShieldsEarlyTicketsButBoundsLatencyWhenWritersLeave() {
        assertFalse(DraftQueue.due(1,0,29,29));
        assertTrue(DraftQueue.due(1,0,30,30));
        assertFalse(DraftQueue.due(1,40,30,30));
        assertFalse(DraftQueue.due(36,40,152,25));
        assertTrue(DraftQueue.due(40,40,152,0));
        assertTrue(DraftQueue.due(1,40,100,100));
        assertFalse(DraftQueue.due(10,0,120,20));
        assertTrue(DraftQueue.due(10,0,120,45));
        assertTrue(DraftQueue.due(32,48,220,0));
        assertTrue(DraftQueue.due(64,0,10,0));
    }

    @Test void waitsForEveryWriterTabAndClosesOnlyAfterTheCommit() {
        for (var key : List.of("a","b","c")) attach(key,key.equals("a")?1:2,nonce->{
            drain.checkWrite("room",key);
            ack(key,"stale",false);
            drain.checkWrite("room",key);
            ack(key,nonce,true);
            ack(key,nonce,false);
            assertThrows(DraftDrain.Busy.class,()->drain.checkWrite("room",key));
        });
        attach("viewer",3,nonce->fail("viewer must not block closing"));
        run(()->{
            assertEquals(3,events.size());
            assertThrows(BusinessException.class,()->run(()->fail()));
            assertThrows(DraftDrain.Busy.class,()->drain.checkWrite("room","a"));
            assertThrows(DraftDrain.Busy.class,()->attach("new",2,n->fail()));
            drain.checkWrite("other","a");
        });
        assertEquals(4,events.stream().filter(s->s.endsWith(":closed")).count());
    }

    @Test void offlineOrDisconnectCannotSilentlyReduceTheRequiredSet() {
        attach("a",1,n->ack("a",n,true));
        assertThrows(BusinessException.class,()->run(()->fail()));
        assertTrue(events.isEmpty());
        attach("b",2,n->drain.detach("b"));
        assertThrows(BusinessException.class,()->run(()->fail()));
        assertTrue(events.contains("a:resume"));
        drain.checkWrite("room","a");
    }

    @Test void unresolvedBackupBlocksClosingAndReleasesAllTabs() {
        attach("a",1,n->ack("a",n,true));
        attach("b",2,n->ack("b",n,false));
        assertThrows(BusinessException.class,()->run(()->fail()));
        assertTrue(events.containsAll(List.of("a:resume","b:resume")));
        drain.checkWrite("room","b");
    }

    @Test void timeoutReleasesTheRoom() {
        attach("a",1,n->ack("a",n,true));
        attach("b",2,n->{});
        assertTrue(assertThrows(BusinessException.class,()->run(()->fail())).getMessage().contains("超时"));
        assertTrue(events.contains("a:resume"));
        drain.checkWrite("room","a");
    }

    @Test void clusterFreezesOnlyLocalTabsUntilMatchingRelease() {
        attach("a",1,n->ack("a",n,true));
        attach("b",1,n->ack("b",n,true));
        assertEquals(Set.of(1L),drain.prepare("room","first",writers,7,"hash"));
        assertEquals(2,events.size());
        drain.release("room","stale",true);
        assertThrows(BusinessException.class,()->drain.prepare("room","first",writers,7,"hash"));
        assertThrows(DraftDrain.Busy.class,()->drain.checkWrite("room","a"));
        drain.release("room","first",false);
        drain.release("room","first",true);
        assertEquals(4,events.size());
        assertTrue(events.containsAll(List.of("a:resume","b:resume")));
    }

    @Test void emptyNodeStillFencesNewTabsAndRejectedAckUnblocksRoom() {
        assertTrue(drain.prepare("room","first",writers,7,"hash").isEmpty());
        assertThrows(DraftDrain.Busy.class,()->attach("late",1,n->fail()));
        drain.release("room","first",false);
        attach("a",1,n->ack("a",n,false));
        assertThrows(BusinessException.class,()->drain.prepare("room","second",writers,7,"hash"));
        drain.checkWrite("room","a");
        assertEquals(List.of("a:drain","a:resume"),events);
    }

    @Test void duplicateAndUnknownVotesCannotReplaceAMissingNodeOrWriter() throws Exception {
        var roster=Set.of("a","b");
        var vote=new DraftCluster.Vote("room",roster);
        vote.reply("a",true,Set.of(1L));
        vote.reply("a",true,Set.of(2L));
        vote.reply("c",true,Set.of(2L));
        assertThrows(BusinessException.class,()->vote.await(System.nanoTime(),writers));
        vote.reply("b",true,Set.of());
        assertThrows(BusinessException.class,()->vote.await(System.nanoTime(),writers));

        var negative=new DraftCluster.Vote("room",roster);
        negative.reply("a",true,writers);
        negative.reply("b",false,Set.of());
        assertThrows(BusinessException.class,()->negative.await(System.nanoTime(),writers));

        var split=new DraftCluster.Vote("room",roster);
        split.reply("b",true,Set.of(2L));
        split.reply("a",true,Set.of(1L));
        split.await(System.nanoTime()+1000000000L,writers);
    }

    @Test void processorIsStableAcrossRosterOrderAndFailoverIsPerDocument() {
        var live=List.of("lease-a","lease-b","lease-c");
        var used=new HashSet<String>();
        for (int i=0;i<100;i++) {
            String room="room-"+i;
            String winner=DraftQueue.leader(room,new LinkedHashSet<>(live));
            used.add(winner);
            assertEquals(winner,DraftQueue.leader(room,new LinkedHashSet<>(live.reversed())));
            var fewer=new HashSet<>(live);
            fewer.remove("lease-b");
            if (winner.equals("lease-b")) assertNotEquals(winner,DraftQueue.leader(room,fewer));
            else assertEquals(winner,DraftQueue.leader(room,fewer));
        }
        assertEquals(Set.copyOf(live),used);
        assertThrows(DraftDrain.Busy.class,()->DraftQueue.leader("room",Set.of()));
    }
}
