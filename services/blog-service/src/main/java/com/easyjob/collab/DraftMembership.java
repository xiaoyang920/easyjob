package com.easyjob.collab;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;

import java.util.Objects;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;

/** All clocks deciding SQL membership are database clocks. A process never renews an expired ID. */
final class DraftMembership {
    private static final Logger log=LoggerFactory.getLogger(DraftMembership.class);
    private final JdbcTemplate db;
    private final String name;
    private final Consumer<String> disconnect;
    private record Lease(String id,long deadline) {}
    private volatile Lease local;

    DraftMembership(JdbcTemplate db,String name,Consumer<String> disconnect) {
        this.db=db;
        this.name=name;
        this.disconnect=disconnect;
    }

    String current() {
        Lease lease=local;
        if (lease==null || System.nanoTime()-lease.deadline>=0) throw new DraftDrain.Busy();
        return lease.id;
    }

    // Renew well before expiry. On an ambiguous failure keep the old registration
    // only until the conservative local deadline. Never reuse its sockets after that.
    synchronized void heartbeat() {
        long started=System.nanoTime();
        long until=started+TimeUnit.SECONDS.toNanos(12);
        Lease old=local;
        try {
            if (old!=null && started-old.deadline<0 && db.update("""
                    UPDATE article_collab_node SET expires_at=TIMESTAMPADD(SECOND,15,UTC_TIMESTAMP(3))
                    WHERE instance_id=? AND expires_at>UTC_TIMESTAMP(3)
                    """,old.id)==1 && System.nanoTime()-old.deadline<0) {
                local=new Lease(old.id,until);
                return;
            }
            retire();
            db.update("DELETE FROM article_collab_node WHERE expires_at<=UTC_TIMESTAMP(3)");
            String id=UUID.randomUUID().toString();
            db.update("""
                    INSERT INTO article_collab_node(instance_id,node_name,expires_at)
                    VALUES(?,?,TIMESTAMPADD(SECOND,15,UTC_TIMESTAMP(3)))
                    """,id,name);
            local=new Lease(id,until);
            log.info("Registered collaboration node {} ({})",name,id);
        } catch (RuntimeException failure) {
            if (old!=null && System.nanoTime()-old.deadline>=0) retire();
            log.warn("Collaboration registration unavailable for {} ({})",name,failure.getClass().getSimpleName());
        }
    }

    synchronized void retire() {
        Lease lease=local;
        local=null;
        if (lease==null) return;
        disconnect.accept(lease.id);
        try {
            db.update("DELETE FROM article_collab_node WHERE instance_id=?",lease.id);
        } catch (org.springframework.dao.DataAccessException unavailable) {
            log.warn("Collaboration node {} awaiting lease expiry",name);
        }
    }

    // Only the queue uses the shorter processing window. A live socket still
    // has a vote in a drain even if its JVM was briefly slow to renew.
    record Processors(Set<String> live, Set<String> eligible) {}

    // Renewals lock a primary row before updating its expiry index. A locking
    // scan of the tiny roster should not take the expiry index first.
    private static String activeNodes(boolean lock) {
        return " FROM article_collab_node " + (lock ? "FORCE INDEX (PRIMARY) " : "")
                + "WHERE expires_at>UTC_TIMESTAMP(3)" + (lock ? " FOR SHARE" : "");
    }

    Processors processors(boolean lock) {
        var live=new java.util.HashSet<String>();
        var eligible=new java.util.HashSet<String>();
        db.query("SELECT instance_id, expires_at>TIMESTAMPADD(SECOND,10,UTC_TIMESTAMP(3))"
                +activeNodes(lock),row->{
            String id=row.getString(1);
            live.add(id);
            if (row.getBoolean(2)) eligible.add(id);
        });
        return new Processors(Set.copyOf(live),Set.copyOf(eligible));
    }

    Set<String> roster(boolean lock) {
        // A different Pub/Sub topic on the same DB must fail to collect votes, not split the room.
        return Set.copyOf(db.queryForList("SELECT instance_id"+activeNodes(lock),String.class));
    }

    // Called under the document lock. A stalled process cannot write through a
    // replacement lease, even if the new process has the same deployment name.
    void checkWrite(String bound) {
        if (!Objects.equals(current(),bound) || db.queryForList("""
                SELECT instance_id FROM article_collab_node
                WHERE instance_id=? AND expires_at>UTC_TIMESTAMP(3) FOR SHARE
                """,String.class,bound).size()!=1 || !bound.equals(current())) throw new DraftDrain.Busy();
    }
}
