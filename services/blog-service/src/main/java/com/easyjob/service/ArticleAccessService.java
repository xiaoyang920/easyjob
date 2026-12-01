package com.easyjob.service;
import com.easyjob.agent.component.ArticleIndexPublisher;
import com.easyjob.component.RedisComponent;
import com.easyjob.exception.BusinessException;
import com.easyjob.constants.RabbitMqConstants;
import com.easyjob.entity.Article;
import com.easyjob.vo.ArticleDetailVO;
import lombok.RequiredArgsConstructor;
import com.easyjob.mapper.ArticleAccessMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import java.util.*;
import java.util.List;
import java.util.Map;

@Service @RequiredArgsConstructor
public class ArticleAccessService {
    private final ArticleAccessMapper store;
    private final ReadingGrowthService growth;
    private final RedisComponent redis;
    private final ArticleIndexPublisher index;
    public record Reader(int level, boolean admin) {}
    public Reader reader(Long uid) {
        if (uid == null) return new Reader(0, false);
        return new Reader(((Number)growth.summary(uid).get("level")).intValue(), isAdmin(uid));
    }
    public boolean isAdmin(Long uid) {
        return uid!=null && !store.findAdmin(uid).isEmpty();
    }
    public static final Set<String> ADMIN_PERMISSIONS=Set.of("overview.read","statistics.read","statistics.templates.manage","articles.read","articles.manage","reviews.read","reviews.manage","categories.read","categories.manage","users.read","users.manage","operations.read","operations.manage","metrics.read","feedback.read","feedback.manage","logs.read");
    public Set<String> permissions(Long uid){
        if(isAdmin(uid))return ADMIN_PERMISSIONS;
        if(uid==null)return Set.of();
        return new HashSet<>(store.findPermissions(uid));
    }
    public boolean hasPermission(Long uid,String permission){return ADMIN_PERMISSIONS.contains(permission) && permissions(uid).contains(permission);}
    public boolean canRead(Long uid,Long author,int required) {
        return required==0 || (uid!=null && uid.equals(author)) || isAdmin(uid)
                || ((Number)growth.summary(uid).get("level")).intValue()>=required;
    }
    public void requireReadablePublished(Article article, Long userId) {
        if (article == null || !Integer.valueOf(1).equals(article.getStatus())
                || Integer.valueOf(1).equals(article.getDeleted())) {
            throw new BusinessException(404, "文章不存在或不可访问");
        }
        int required = article.getRequiredLevel() == null ? 0 : article.getRequiredLevel();
        if (!canRead(userId, article.getUserId(), required)) {
            throw new BusinessException(403, "尚未达到文章阅读等级");
        }
    }
    public void apply(ArticleDetailVO detail,Long uid,Long author,int required) {
        Map<String, Object> progress=growth.summary(uid); int level=((Number)progress.get("level")).intValue();
        boolean admin=isAdmin(uid);
        boolean allowed=required==0 || (uid!=null && uid.equals(author)) || admin || level>=required;
        detail.setRequiredLevel(required); detail.setReaderLevel(level); detail.setViewerAdmin(admin);
        detail.setCanReadFull(allowed); detail.setReadingProgress(progress);
        long threshold=growth.rules().stream().filter(r->((Number)r.get("level")).intValue()==required)
                .mapToLong(r->((Number)r.get("minSeconds")).longValue()).findFirst().orElse(0);
        detail.setSecondsToUnlock(allowed?0:Math.max(0,threshold-((Number)progress.get("totalSeconds")).longValue()));
        if(!allowed) detail.setContent(null);
    }
    @Transactional public void setRequiredLevel(Long aid,Long uid,Integer level) {
        if(!isAdmin(uid) && !hasPermission(uid,"articles.manage")) throw new BusinessException(403,"没有设置文章阅读等级的权限");
        if(level==null || growth.rules().stream().noneMatch(r->((Number)r.get("level")).intValue()==level))
            throw new BusinessException(400,"阅读等级无效");
        List<Map<String, Object>> rows=store.lockArticle(aid);
        if(rows.isEmpty()) throw new BusinessException(404,"文章不存在");
        store.updateRequiredLevel(level,aid);
        redis.deleteArticleDetail(aid);
        index.publish(aid,"UPDATE",RabbitMqConstants.ROUTING_KEY_UPDATE);
    }
}
