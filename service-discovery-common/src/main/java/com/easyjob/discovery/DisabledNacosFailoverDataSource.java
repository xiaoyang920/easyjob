package com.easyjob.discovery;

import com.alibaba.nacos.client.naming.backups.FailoverData;
import com.alibaba.nacos.client.naming.backups.FailoverDataSource;
import com.alibaba.nacos.client.naming.backups.FailoverSwitch;

import java.util.Map;

/** Registry outages are handled by the bounded in-memory snapshot. */
public final class DisabledNacosFailoverDataSource implements FailoverDataSource {
    @Override
    public FailoverSwitch getSwitch() {
        return new FailoverSwitch(false);
    }

    @Override
    public Map<String, FailoverData> getFailoverData() {
        return Map.of();
    }
}
