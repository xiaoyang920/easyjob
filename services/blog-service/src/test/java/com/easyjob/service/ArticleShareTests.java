package com.easyjob.service;

import com.easyjob.dto.ShareDTO;
import com.easyjob.entity.Article;
import com.easyjob.entity.UserAction;
import com.easyjob.enums.ActionTypeEnum;
import com.easyjob.exception.BusinessException;
import com.easyjob.mapper.ArticleMapper;
import com.easyjob.mapper.UserActionMapper;
import com.easyjob.service.impl.ArticleServiceImpl;
import com.easyjob.utils.UserContext;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.InOrder;
import org.springframework.test.util.ReflectionTestUtils;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.inOrder;
import static org.mockito.Mockito.CALLS_REAL_METHODS;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class ArticleShareTests {
    private final ArticleMapper articles = mock(ArticleMapper.class);
    private final UserActionMapper actions = mock(UserActionMapper.class);
    private final ArticleServiceImpl service = new ArticleServiceImpl();

    @BeforeEach
    void setUp() {
        UserContext.setUserId(9L);
        ReflectionTestUtils.setField(service, "articleMapper", articles);
        ReflectionTestUtils.setField(service, "userActionMapper", actions);
        ArticleAccessService access = mock(ArticleAccessService.class, CALLS_REAL_METHODS);
        ReflectionTestUtils.setField(service, "articleAccess", access);
        Article article = new Article();
        article.setUserId(7L);
        article.setStatus(1);
        when(articles.lockForInteraction(42L)).thenReturn(article);
    }

    @AfterEach
    void clearUser() {
        UserContext.clear();
    }

    @Test
    void firstShareLocksArticleBeforeStoringTheActionAndIncrementing() {
        when(actions.insert(any(UserAction.class))).thenReturn(1);
        when(articles.getShareCount(42L)).thenReturn(11);

        assertEquals(11, service.recordArticleShare(new ShareDTO(42L, null, 0)));

        InOrder order = inOrder(articles, actions);
        order.verify(articles).lockForInteraction(42L);
        order.verify(actions).selectOne(any(), eq(false));
        order.verify(actions).insert(argThat((UserAction action) -> action.getUserId().equals(9L)
                && action.getArticleId().equals(42L) && action.getCommentId().equals(0L)
                && action.getActionType() == ActionTypeEnum.ARTICLE_SHARE.getCode()));
        order.verify(articles).changeShareCount(42L, 1);
        order.verify(articles).getShareCount(42L);
    }

    @Test
    void sharingAgainViaAnotherChannelUpdatesTheActionWithoutIncrementing() {
        UserAction existing = new UserAction();
        existing.setActionCount(0);
        when(actions.selectOne(any(), eq(false))).thenReturn(existing);
        when(articles.getShareCount(42L)).thenReturn(11);

        assertEquals(11, service.recordArticleShare(new ShareDTO(42L, null, 3)));

        assertEquals(3, existing.getActionCount());
        verify(actions).updateById(existing);
        verify(actions, never()).insert(any(UserAction.class));
        verify(articles, never()).changeShareCount(42L, 1);
    }

    @Test
    void failedActionInsertDoesNotIncrementTheCounter() {
        assertThrows(BusinessException.class, () -> service.recordArticleShare(new ShareDTO(42L, null, 0)));
        verify(articles, never()).changeShareCount(42L, 1);
    }

    @Test
    void unpublishedArticleRejectsShareBeforeWriting() {
        Article draft = new Article();
        draft.setStatus(0);
        when(articles.lockForInteraction(42L)).thenReturn(draft);
        assertEquals(404, assertThrows(BusinessException.class,
                () -> service.recordArticleShare(new ShareDTO(42L, null, 0))).getCode());
        verify(actions, never()).insert(any(UserAction.class));
        verify(articles, never()).changeShareCount(42L, 1);
    }
}
