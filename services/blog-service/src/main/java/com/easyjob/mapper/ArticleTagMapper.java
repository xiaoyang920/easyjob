package com.easyjob.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.easyjob.entity.ArticleTag;
import com.easyjob.vo.TagVO;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.util.List;

@Mapper
public interface ArticleTagMapper extends BaseMapper<ArticleTag> {
    
    void ensureTags(@Param("names") List<String> names);
    
    /**
     * 搜索标签（用于联想）
     */
    List<TagVO> searchTags(@Param("keyword") String keyword, @Param("limit") Integer limit);
    
    /**
     * 获取热门标签
     */
    List<TagVO> getHotTags(@Param("limit") Integer limit);
    
    /**
     * 根据文章ID获取标签列表
     */
    List<TagVO> getTagsByArticleId(@Param("articleId") Long articleId);
    
    void changeArticleTagCounts(@Param("articleId") Long articleId, @Param("delta") int delta);
}
