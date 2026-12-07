package com.easyjob.mapper;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.util.List;
import java.util.Map;

@Mapper
public interface PluginShopMapper {
    List<Map<String, Object>> list(@Param("uid") long uid, @Param("offset") int offset);

    Map<String, Object> lockProduct(@Param("id") String id);

    String existingOrder(@Param("uid") long uid, @Param("id") String id);

    void recordOrder(@Param("uid") long uid, @Param("id") String id,
                     @Param("orderId") String orderId, @Param("price") int price);
}
