package com.easyjob.collab;

import com.easyjob.exception.BusinessException;
import java.util.HashSet;
import java.util.Set;
import java.util.Map;
import java.util.HashMap;
import java.util.UUID;

/** Internal trial membership is separate from the per-document member role. */
final class DraftPilot {
    private final Set<Long> users;

    private final Map<Long, Set<String>> rooms;

    DraftPilot(String configured) { this(configured,""); }

    DraftPilot(String configured,String grants) {
        var ids = new HashSet<Long>();
        if (!configured.isBlank()) {
            for (var entry : configured.split(",", -1)) {
                String id = entry.strip();
                if (!id.matches("[1-9][0-9]{0,18}"))
                    throw new IllegalArgumentException("Invalid easyjob.collab.pilot-users");
                ids.add(Long.parseLong(id));
            }
        }
        users = Set.copyOf(ids);
        // Scoped eligibility never creates membership or author privileges.
        rooms = new HashMap<>();
        if (!grants.isBlank()) for (String entry: grants.split(",",-1)) {
            String[] pair=entry.strip().split(":",-1);
            if (pair.length!=2 || !pair[0].matches("[1-9][0-9]{0,18}")
                    || !UUID.fromString(pair[1]).toString().equals(pair[1]))
                throw new IllegalArgumentException("Invalid easyjob.collab.room-guests");
            rooms.computeIfAbsent(Long.parseLong(pair[0]),ignored->new HashSet<>()).add(pair[1]);
        }
    }

    boolean includes(long user) {
        return users.contains(user);
    }

    boolean mayConnect(long user) { return includes(user) || rooms.containsKey(user); }

    boolean eligibleFor(long user,String session) {
        return includes(user) || (session!=null && rooms.getOrDefault(user,Set.of()).contains(session));
    }

    Set<Long> allowedOwners() { return users; }

    void require(long user) {
        if (!includes(user)) throw new BusinessException(403, "多人协作暂限内测账号使用");
    }
}
