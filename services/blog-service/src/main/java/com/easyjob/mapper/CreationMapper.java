package com.easyjob.mapper;

import java.util.List;
import java.util.Map;

public interface CreationMapper {
    record Filter(long owner, boolean admin, String type, Integer state, int offset, int size) {}
    long count(Filter filter);
    List<Map<String, Object>> list(Filter filter);
}
