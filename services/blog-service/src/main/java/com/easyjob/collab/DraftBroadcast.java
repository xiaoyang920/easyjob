package com.easyjob.collab;

import java.util.LinkedHashMap;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;

/** Best-effort outbound notifications only. Never enqueue votes, locks or editor operations. */
final class DraftBroadcast implements AutoCloseable {
    private record Pending(String frame, long queuedAt) {}
    private final LinkedHashMap<String,Pending> queue=new LinkedHashMap<>();
    private final int capacity;
    private final Consumer<String> publish;
    private final Thread worker;
    private boolean closed;

    DraftBroadcast(String name,int capacity,Consumer<String> publish) {
        this.capacity=capacity;
        this.publish=publish;
        worker=Thread.ofPlatform().daemon(true).name(name).unstarted(this::run);
    }

    synchronized void offer(String key,String frame) {
        if (closed) return;
        // Move updated entries to the end so overload evicts the least recent key.
        queue.putLast(key,new Pending(frame,System.nanoTime()));
        if (queue.size()>capacity) queue.pollFirstEntry();
        if (worker.getState()==Thread.State.NEW) worker.start();
        notifyAll();
    }

    private synchronized Pending take() throws InterruptedException {
        while (!closed && queue.isEmpty()) wait();
        return closed ? null : queue.pollFirstEntry().getValue();
    }

    private void run() {
        try {
            for (Pending item; (item=take())!=null;) {
                // The next pull / cursor sample supersedes stale events after an outage.
                if (System.nanoTime()-item.queuedAt<TimeUnit.SECONDS.toNanos(5))
                    publish.accept(item.frame);
            }
        } catch (InterruptedException stopped) {
            Thread.currentThread().interrupt();
        }
    }

    @Override public synchronized void close() {
        closed=true;
        queue.clear();
        worker.interrupt();
    }
}
