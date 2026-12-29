package com.easyjob.media.mapper;

import com.easyjob.media.model.VideoSubmission.Row;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

@Mapper
public interface SubmissionMapper {
    Row find(@Param("owner") long owner, @Param("id") String id, @Param("lock") boolean lock);
    int save(@Param("owner") long owner, @Param("id") String id, @Param("draft") String draft);
    int submit(@Param("owner") long owner, @Param("id") String id);
    int discard(@Param("owner") long owner, @Param("id") String id);
}
