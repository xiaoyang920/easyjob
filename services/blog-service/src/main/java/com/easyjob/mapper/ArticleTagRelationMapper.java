package com.easyjob.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.easyjob.entity.ArticleTagRelation;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.util.List;

@Mapper
public interface ArticleTagRelationMapper extends BaseMapper<ArticleTagRelation> {
    
    /**
     * 根据文章ID删除所有关联
     */
    void deleteByArticleId(@Param("articleId") Long articleId);
    
    void insertByTagNames(@Param("articleId") Long articleId, @Param("names") List<String> names);
}
