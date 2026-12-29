package com.easyjob.security;
import java.util.Set;
public final class RoutePolicy {
    public enum Access { PUBLIC, OPTIONAL, REQUIRED, INTERNAL }
    private RoutePolicy(){}
    public static boolean agentRoute(String path){return path.equals("/api/agent")||path.startsWith("/api/agent/");}
    public static boolean mediaRoute(String path){return path.equals("/api/media")||path.startsWith("/api/media/");}
    public static String audience(String path){return authRoute(path)?"easyjob-auth":agentRoute(path)?"easyjob-agent":mediaRoute(path)?"easyjob-media":"easyjob-blog";}
    public static boolean authRoute(String path){return path.startsWith("/api/auth/")||path.startsWith("/api/account/")||path.matches("/api/admin/accounts/[0-9]+/security");}
    public static boolean mediaPlayback(String method, String path) {
        return ("GET".equals(method) || "HEAD".equals(method))
                && path.matches("/api/media/[0-9a-f]{32}/content/(stream|cover|master[.]m3u8|v[0-2][.](m3u8|ts))");
    }
    public static boolean videoChannel(String method, String path) {
        return ("GET".equals(method) && path.matches("/api/media/videos(/[0-9a-f]{32}(/analysis)?)?"))
                || ("POST".equals(method) && path.matches("/api/media/videos/[0-9a-f]{32}/view"));
    }
    public static boolean videoInteractionRead(String method, String path) {
        return "GET".equals(method) && (path.matches("/ws/video/[0-9a-f]{32}") ||
                path.matches("/api/videos/[0-9a-f]{32}/(danmaku|comments(/[1-9][0-9]*(/replies)?)?)"));
    }
    public static Access access(String method,String path){
        if (videoInteractionRead(method,path) || ("POST".equals(method) && videoChannel(method,path))
                || ("GET".equals(method) && path.equals("/api/recommendation/feed"))) return Access.OPTIONAL;
        if(path.startsWith("/internal")||path.startsWith("/actuator")||path.startsWith("/error"))return Access.INTERNAL;
        if("GET".equals(method)&&path.equals("/api/auth/jwks"))return Access.PUBLIC;
        if("GET".equals(method)&&path.equals("/api/agent/browser/ws"))return Access.PUBLIC;
        // Only the media service can validate a short-lived, file-scoped playback ticket.
        if (mediaPlayback(method, path) || videoChannel(method, path)) return Access.PUBLIC;
        if("POST".equals(method)&&Set.of("/api/auth/login","/api/auth/register","/api/auth/login-by-email","/api/auth/send-code","/api/auth/refresh","/api/auth/logout","/api/auth/password/code","/api/auth/password/reset").contains(path))return Access.PUBLIC;
        if("GET".equals(method)&&(Set.of("/api/article/list","/api/article/recommend","/api/category/list","/api/comment/list","/api/comment/replies","/api/comment/thread","/api/comment/quotes","/api/comment/quote-markers","/api/search").contains(path)||path.startsWith("/api/article/detail/")||path.matches("/api/article/user/[0-9]+")||path.startsWith("/api/user/space/")||path.startsWith("/api/search/")))return Access.OPTIONAL;
        if("POST".equals(method)&&path.matches("/api/article/[0-9]+/view"))return Access.OPTIONAL;
        if("GET".equals(method)&&(path.startsWith("/uploads/")||path.equals("/")))return Access.PUBLIC;
        return Access.REQUIRED;
    }
}
