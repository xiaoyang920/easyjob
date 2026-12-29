package com.easyjob.media.mapper;

import java.util.List;
import org.apache.ibatis.annotations.*;

@Mapper
public interface AnalysisMapper {
    String VIDEO = "status='ready' AND kind='video'";
    String ACCESS = VIDEO + " AND (owner_id=#{user} OR (review_status='approved' AND published_at IS NOT NULL))";
    record Analysis(String status, String result, double duration, String title, long revision, boolean mine, String source) {}

    @Select("SELECT ai_status,CAST(ai_result AS CHAR),duration,video_title,review_version,IF(owner_id=#{user},1,0),job_token FROM media_item WHERE id=#{id} AND " + ACCESS)
    Analysis read(String id, Long user);

    @Select("SELECT COUNT(*) FROM media_item WHERE id=#{id} AND review_version=#{revision} AND " + ACCESS)
    int visible(String id, Long user, long revision);

    @Select("SELECT id FROM media_item WHERE " + VIDEO + " AND ai_status='queued' AND ai_next<=UNIX_TIMESTAMP() ORDER BY ai_next,seq LIMIT 8")
    List<String> due();

    @Update("UPDATE media_item SET ai_next=UNIX_TIMESTAMP()+120 WHERE id=#{id} AND " + VIDEO + " AND ai_status='queued' AND ai_next<=UNIX_TIMESTAMP()")
    int schedule(String id);

    @Update("UPDATE media_item SET ai_status='running',ai_attempts=ai_attempts+1,ai_token=#{token},ai_next=UNIX_TIMESTAMP()+120 WHERE id=#{id} AND " + VIDEO + " AND ai_status='queued' AND ai_attempts<3")
    int claim(String id, String token);

    @Select("SELECT job_token FROM media_item WHERE id=#{id} AND ai_token=#{token} AND " + VIDEO)
    String source(String id, String token);

    @Update("UPDATE media_item SET ai_next=UNIX_TIMESTAMP()+120 WHERE id=#{id} AND ai_token=#{token} AND " + VIDEO)
    int renew(String id, String token);

    @Update("UPDATE media_item SET ai_status='ready',ai_result=#{result},ai_token=NULL,ai_next=0,video_index_dirty=(video_index_dirty OR published_at IS NOT NULL) WHERE id=#{id} AND ai_token=#{token} AND " + VIDEO)
    int finish(String id, String token, String result);

    @Update("UPDATE media_item SET ai_status='queued',ai_attempts=ai_attempts-1,ai_next=UNIX_TIMESTAMP()+30,ai_token=NULL WHERE id=#{id} AND ai_token=#{token} AND " + VIDEO)
    int defer(String id, String token);

    String FAIL = "UPDATE media_item SET ai_status=IF(ai_attempts>=3,'failed','queued'),ai_next=UNIX_TIMESTAMP()+60*ai_attempts,ai_token=NULL WHERE ai_status='running' AND " + VIDEO;

    @Update(FAIL + " AND id=#{id} AND ai_token=#{token}")
    int fail(String id, String token);

    @Update(FAIL + " AND ai_next<=UNIX_TIMESTAMP() LIMIT 20")
    int expire();

    @Update("UPDATE media_item SET ai_status='queued',ai_attempts=0,ai_next=0 WHERE id=#{id} AND owner_id=#{user} AND " + VIDEO + " AND ai_status='failed'")
    int retry(String id, long user);
}
