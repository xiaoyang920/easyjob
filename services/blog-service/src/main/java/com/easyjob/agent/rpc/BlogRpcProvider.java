package com.easyjob.agent.rpc;

import com.easyjob.agent.security.AgentServiceAuth;
import com.easyjob.agent.service.AgentDraftService;
import com.easyjob.agent.service.AgentAccountService;
import com.easyjob.exception.BusinessException;
import com.easyjob.service.ArticleRevisionService;
import com.easyjob.rpc.v1.*;
import org.springframework.web.server.ResponseStatusException;
import java.util.function.Supplier;
import com.easyjob.observability.RequestTrace;
import com.easyjob.rpc.v1.Identity;

/** Reuses the business service transaction, approval hash and optimistic lock checks. */
public class BlogRpcProvider extends DubboBlogRpcTriple.BlogRpcImplBase {
    private final AgentServiceAuth auth;
    private AgentAccountService accounts;
    public BlogRpcProvider accounts(AgentAccountService service) { accounts = service; return this; }
    private final AgentDraftService drafts;
    private final ArticleRevisionService revisions;
    private com.easyjob.agent.service.AgentBlogQueryService queries;
    public BlogRpcProvider queries(com.easyjob.agent.service.AgentBlogQueryService value) { queries=value; return this; }
    public BlogRpcProvider(AgentServiceAuth auth, AgentDraftService drafts, ArticleRevisionService revisions) {
        this.auth = auth; this.drafts = drafts; this.revisions = revisions;
    }
    private long user(DraftRequest request) {
        Identity identity = request.getIdentity();
        return auth.delegated(identity,request.getRunId(),request.getExecutionToken());
    }
    private Reply reply(Identity identity, String method, String runId, Supplier<java.lang.Object> action) {
        long started=System.nanoTime();
        try(RequestTrace trace=new com.easyjob.observability.RequestTrace(identity.getTraceId(),runId)) {
            Reply result=reply(action);
            org.slf4j.LoggerFactory.getLogger(BlogRpcProvider.class).info("rpc_server trace={} run={} method={} status={} duration_ms={}",
                com.easyjob.observability.RequestTrace.current(),org.slf4j.MDC.get("run_id"),method,
                result.hasError()?result.getError().getStatus():200,(System.nanoTime()-started)/1_000_000);
            return result;
        }
    }
    private Reply reply(Supplier<java.lang.Object> action) {
        try { return Reply.newBuilder().setData(RpcValues.encode(action.get())).build(); }
        catch (ResponseStatusException e) { return error(e.getStatusCode().value(), "业务操作未完成"); }
        catch (BusinessException e) { return error(e.getCode(), e.getMessage()); }
        catch (Exception e) { return error(500, "业务服务暂时不可用"); }
    }
    private Reply error(int status, String message) {
        return Reply.newBuilder().setError(com.easyjob.rpc.v1.Error.newBuilder().setStatus(status).setMessage(message)).build();
    }
    private long account(Identity identity) {
        if (!identity.getAuthSessionId().matches("[a-f0-9]{64}") || identity.getAuthVersion() < 0)
            throw new ResponseStatusException(org.springframework.http.HttpStatus.FORBIDDEN);
        return auth.delegated(identity, null, null);
    }
    @Override public Reply listDecorations(CoinsRequest r) {
        return reply(r.getIdentity(), "ListDecorations", null, () -> accounts.decorations(account(r.getIdentity())));
    }
    @Override public Reply applyApprovedAction(ApprovedAccountAction r) {
        return reply(r.getIdentity(), "ApplyApprovedAction", r.getRunId(), () -> accounts.apply(account(r.getIdentity()), r));
    }
    @Override public Reply listOrders(OrdersRequest r) {
        return reply(r.getIdentity(), "ListOrders", null, () -> queries.orders(account(r.getIdentity()), r));
    }
    @Override public Reply readCoins(CoinsRequest r) {
        return reply(r.getIdentity(), "ReadCoins", null, () -> queries.coins(account(r.getIdentity())));
    }
    @Override public Reply listNotifications(NotificationsRequest r) {
        return reply(r.getIdentity(), "ListNotifications", null, () -> queries.notifications(account(r.getIdentity()), r));
    }
    @Override public Reply listFavorites(FavoritesRequest r) {
        return reply(r.getIdentity(), "ListFavorites", null, () ->
            queries.favorites(account(r.getIdentity()), r));
    }
    @Override public Reply listDrafts(DraftRequest r) {
        return reply(r.getIdentity(),"ListDrafts",r.getRunId(),() -> revisions.ownDrafts(user(r), r.getKeyword()));
    }
    @Override public Reply readDraft(DraftRequest r) {
        return reply(r.getIdentity(),"ReadDraft",r.getRunId(),() -> revisions.ownDraft(user(r), r.getArticleId()));
    }
    @Override public Reply saveDraft(DraftRequest r) {
        return reply(r.getIdentity(),"SaveDraft",r.getRunId(),() -> drafts.save(user(r), new AgentDraftService.DraftRequest(
                r.getRunId(), r.getExecutionToken(), r.getArticleId(), r.getTitle(), r.getSummary(),
                r.getMarkdown(), r.getHtml(), r.getDraftHash(), r.hasBaseDraftHash() ? r.getBaseDraftHash() : null,
                r.hasExpectedRevisionId() ? r.getExpectedRevisionId() : null,
                r.hasExpectedLockVersion() ? r.getExpectedLockVersion() : null,r.getSavePermit())));
    }
    @Override public Reply draftReceipt(DraftRequest r) { return reply(r.getIdentity(),"DraftReceipt",r.getRunId(),() -> drafts.receipt(user(r),r.getRunId())); }
    @Override public Reply readPublic(BlogQuery r) {
        return reply(r.getIdentity(),"ReadPublic",null,() -> { auth.verify(r.getIdentity().getServiceKey(),Long.toString(r.getIdentity().getUserId())); return queries.read(r); });
    }
    @Override public Reply maintenance(BlogQuery r) {
        return reply(r.getIdentity(),"Maintenance",null,() -> { auth.verify(r.getIdentity().getServiceKey(),Long.toString(r.getIdentity().getUserId())); return queries.maintenance(r); });
    }
}
