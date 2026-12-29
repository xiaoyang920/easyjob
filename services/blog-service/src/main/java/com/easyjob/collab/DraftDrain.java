package com.easyjob.collab;

import com.easyjob.exception.BusinessException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.*;
import java.util.concurrent.TimeUnit;

/** Local half of a drain. Never wait for a tab inside a SQL transaction. */
final class DraftDrain {
    interface Sender { void send(String message) throws Exception; }
    record Tab(String room, long user, Sender sender) {}
    static final class Busy extends RuntimeException {}
    private static final ObjectMapper JSON = new ObjectMapper();
    private final Map<String,Tab> tabs = new HashMap<>();
    private final Map<String,Round> rounds = new HashMap<>();

    private static final class Round {
        final String nonce;
        final long version;
        final String hash;
        final Map<String,Tab> editors = new HashMap<>();
        final Set<String> waiting = new HashSet<>();
        final long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        boolean frozen;
        String error;
        Round(String nonce,long version, String hash) { this.nonce=nonce; this.version=version; this.hash=hash; }
    }

    synchronized void attach(String key, Tab tab) {
        if (rounds.containsKey(tab.room)) throw new Busy();
        tabs.put(key, tab);
    }

    synchronized void detach(String key) {
        var tab=tabs.remove(key);
        if (tab==null) return;
        var round=rounds.get(tab.room);
        if (round!=null && !round.frozen && round.editors.containsKey(key)) {
            round.error="有编辑端断开连接，请重新连接后重试";
            notifyAll();
        }
    }

    synchronized void checkQueued(String room) {
        var round=rounds.get(room);
        if (round!=null && round.frozen) throw new Busy();
    }

    synchronized void checkWrite(String room, String key) {
        var round=rounds.get(room);
        if (round!=null && (round.frozen || !round.waiting.contains(key))) throw new Busy();
    }

    synchronized void acknowledge(String room,String key,JsonNode input) {
        var round=rounds.get(room);
        if (round==null || round.frozen || !round.nonce.equals(input.path("nonce").asText())
                || !round.waiting.remove(key)) return;
        if (!input.path("ok").asBoolean(false))
            round.error="有编辑端存在未处理的本地修改，请先恢复或导出并处理副本";
        else if (!input.path("version").isIntegralNumber() || input.path("version").asLong()!=round.version
                || !round.hash.equals(input.path("hash").asText()))
            round.error="同步期间正文有更新，请核对最新内容后重试";
        notifyAll();
    }

    private static BusinessException conflict(String message) { return new BusinessException(409,message); }

    private synchronized void begin(String room,Set<Long> writers,Round round,boolean requireAll) {
        if (rounds.containsKey(room)) throw conflict("正在等待协作者同步，请勿重复操作");
        var absent=new HashSet<>(writers);
        tabs.forEach((key,tab)->{
            if (room.equals(tab.room) && writers.contains(tab.user)) {
                round.editors.put(key,tab);
                absent.remove(tab.user);
            }
        });
        if (writers.isEmpty() || (requireAll && !absent.isEmpty()))
            throw conflict("有编辑成员不在线，请先联系对方重新打开文档并同步修改");
        round.waiting.addAll(round.editors.keySet());
        rounds.put(room,round);
    }

    private synchronized void freeze(Round round) {
        while (true) {
            if (round.error!=null) throw conflict(round.error);
            long remaining=round.deadline-System.nanoTime();
            if (remaining<=0) throw conflict("等待编辑端同步超时，请检查网络和其他打开的标签页后重试");
            if (round.waiting.isEmpty()) {
                round.frozen=true;
                return;
            }
            try { TimeUnit.NANOSECONDS.timedWait(this,remaining); }
            catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
                throw conflict("同步已中断，请重试");
            }
        }
    }

    private static String event(String type, Round round) {
        return JSON.createObjectNode().put("type",type).put("nonce",round.nonce).toString();
    }

    private void request(Round round) {
        String message=event("drain",round);
        for (var tab:round.editors.values()) {
            try { tab.sender.send(message); }
            catch (Exception ex) { throw conflict("无法通知编辑端，请检查连接后重试"); }
        }
        freeze(round);
    }

    // Even an instance without writers must block new attachments before voting.
    Set<Long> prepare(String room, String nonce, Set<Long> writers, long version, String hash) {
        var round=new Round(nonce,version,hash);
        begin(room,writers,round,false);
        try { request(round); }
        catch (RuntimeException failure) {
            release(room,nonce,false);
            throw failure;
        }
        var present=new HashSet<Long>();
        round.editors.values().forEach(tab->present.add(tab.user));
        return present;
    }

    void release(String room,String nonce,boolean closed) {
        List<Tab> recipients;
        Round round;
        synchronized (this) {
            round=rounds.get(room);
            if (round==null || !round.nonce.equals(nonce)) return;
            rounds.remove(room);
            round.error="协作同步已取消，请重试";
            notifyAll();
            recipients=tabs.values().stream().filter(t->room.equals(t.room)).toList();
        }
        String message=event(closed?"closed":"resume",round);
        for (var tab:recipients) {
            try { tab.sender.send(message); }
            catch (Exception ignored) { /* the client reconnects on a missing release */ }
        }
    }

    void run(String room,Set<Long> writers,long version,String hash,Runnable commit) {
        run(room,writers,version,hash,true,commit);
    }

    void run(String room,Set<Long> writers,long version,String hash,boolean closeOnSuccess,Runnable commit) {
        var round=new Round(UUID.randomUUID().toString(),version,hash);
        begin(room,writers,round,true);
        boolean closed=false;
        try {
            request(round);
            commit.run();
            closed=closeOnSuccess;
        } finally {
            release(room,round.nonce,closed);
        }
    }
}
