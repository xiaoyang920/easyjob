package com.easyjob.mapper;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

@Mapper
public interface AccountActionMapper {
    int record(@Param("runId") String runId, @Param("uid") long uid,
               @Param("approval") String approval, @Param("hash") String hash);
    Long lockNotice(@Param("uid") long uid, @Param("id") long id);
}
