package com.easyjob.service.impl;

import com.baomidou.mybatisplus.extension.service.impl.ServiceImpl;
import com.easyjob.component.RedisComponent;
import com.easyjob.entity.ArticleTag;
import com.easyjob.exception.BusinessException;
import com.easyjob.mapper.ArticleTagMapper;
import com.easyjob.mapper.ArticleTagRelationMapper;
import com.easyjob.service.ArticleTagService;
import com.easyjob.vo.TagVO;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.ArrayList;
import java.util.List;
import java.util.Objects;

@Service
public class ArticleTagServiceImpl extends ServiceImpl<ArticleTagMapper, ArticleTag> implements ArticleTagService {
    private static final int MAX_TAG_RESULTS = 50;
    
    @Autowired
    private ArticleTagMapper articleTagMapper;
    
    @Autowired
    private ArticleTagRelationMapper articleTagRelationMapper;
    @Autowired
    private RedisComponent redisComponent;
    /**
     * 搜索标签（用于联想）
     */
    @Override
    public List<TagVO> searchTags(String keyword, Integer limit) {
        if (keyword == null || keyword.trim().isEmpty()) {
            return new ArrayList<>();
        }
        if (limit == null || limit <= 0) {
            limit = 10;
        }
        return articleTagMapper.searchTags(keyword.trim(), Math.min(limit, MAX_TAG_RESULTS));
    }
    
    @Override
    public List<TagVO> getHotTags(Integer limit) {
        if (limit == null || limit <= 0) {
            limit = 10;
        }
        int size = Math.min(limit, MAX_TAG_RESULTS);
        List<TagVO> hotTags = redisComponent.getHotTags(size);
        if (hotTags != null) {
            return hotTags;
        }
        hotTags = articleTagMapper.getHotTags(size);
        redisComponent.saveHotTags(size, hotTags);
        return hotTags;
    }
    
    @Override
    public List<TagVO> getTagsByArticleId(Long articleId) {
        if (articleId == null) {
            return new ArrayList<>();
        }
        return articleTagMapper.getTagsByArticleId(articleId);
    }
    
    /**
     * 处理文章标签
     * 1. 先删除旧的关联关系（并减少旧标签的使用次数）
     * 2. 创建不存在的标签
     * 3. 建立新的关联关系（并增加新标签的使用次数）
     */
    @Override
    @Transactional
    public void handleArticleTags(Long articleId, List<String> tagNames) {
        if (articleId == null) {
            throw new BusinessException("文章ID不能为空");
        }
        
        removeArticleTags(articleId);
        List<String> names = tagNames == null ? List.of() : tagNames.stream()
                .filter(Objects::nonNull)
                .map(String::trim)
                .filter(name -> !name.isEmpty())
                .distinct()
                .toList();
        if (names.isEmpty()) return;

        articleTagMapper.ensureTags(names.stream().sorted().toList());
        articleTagRelationMapper.insertByTagNames(articleId, names);
        articleTagMapper.changeArticleTagCounts(articleId, 1);
    }
    
    /**
     * 删除文章的所有标签关联
     * 同时减少相关标签的使用次数
     */
    @Override
    @Transactional
    public void removeArticleTags(Long articleId) {
        if (articleId == null) {
            return;
        }
        
        articleTagMapper.changeArticleTagCounts(articleId, -1);
        articleTagRelationMapper.deleteByArticleId(articleId);
    }
}
