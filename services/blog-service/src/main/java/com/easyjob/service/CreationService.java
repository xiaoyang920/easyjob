package com.easyjob.service;

import com.easyjob.exception.BusinessException;
import com.easyjob.mapper.CreationMapper;
import com.easyjob.vo.PageVO;
import java.util.Map;
import java.util.Set;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
@RequiredArgsConstructor
public class CreationService {
    private final CreationMapper creations;
    private final ArticleAccessService access;

    @Transactional(readOnly = true)
    public PageVO<Map<String, Object>> list(Long userId, boolean admin, String type, Integer state, int page, int size) {
        if (userId == null) throw new BusinessException(401, "请先登录");
        if (admin && !access.isAdmin(userId)) throw new BusinessException(403, "需要管理员权限");
        ArticleRevisionService.bounds(page, size);
        if (!Set.of("all", "article", "video").contains(type)
                || (state != null && (state < 0 || state > 4))
                || (admin && (state == null || state == 0))) throw new BusinessException(400, "稿件筛选条件无效");
        var filter = new CreationMapper.Filter(userId, admin, type, state, (page - 1) * size, size);
        long total = creations.count(filter);
        return new PageVO<>(creations.list(filter), total, (long) size, (long) page, (total + size - 1) / size);
    }
}
