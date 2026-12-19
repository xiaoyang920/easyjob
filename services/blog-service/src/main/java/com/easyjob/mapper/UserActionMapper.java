package com.easyjob.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.easyjob.entity.UserAction;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import java.util.List;

@Mapper
public interface UserActionMapper extends BaseMapper<UserAction> {
    record Change(long userId, long revision) {}
    void markFavoritesChanged(@Param("uid") long uid);
    List<Change> pendingFavorites();
    int claimFavorites(Change event);
    int confirmFavorites(Change event);

}
