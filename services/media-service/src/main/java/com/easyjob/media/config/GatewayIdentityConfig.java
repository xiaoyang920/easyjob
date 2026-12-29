package com.easyjob.media.config;

import com.easyjob.security.IdentityTokens;
import com.easyjob.security.RoutePolicy;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.util.Collections;
import java.util.List;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.HttpStatus;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.security.oauth2.jwt.JwtDecoder;
import org.springframework.security.oauth2.jwt.JwtException;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.servlet.HandlerInterceptor;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

@Configuration
public class GatewayIdentityConfig implements WebMvcConfigurer, HandlerInterceptor {
    private final JwtDecoder decoder;

    public GatewayIdentityConfig(@Value("${media.gateway-key}") String keyFile) {
        decoder = IdentityTokens.decoder(IdentityTokens.key(keyFile), "easyjob-gateway",
                "easyjob-media", IdentityTokens.INTERNAL);
    }

    @Override
    public void addInterceptors(InterceptorRegistry registry) {
        registry.addInterceptor(this).addPathPatterns("/api/media", "/api/media/**");
    }

    @Override
    public boolean preHandle(HttpServletRequest request, HttpServletResponse response, Object handler) {
        List<String> headers = Collections.list(request.getHeaders(IdentityTokens.HEADER));
        String path = request.getRequestURI();
        String method = request.getMethod();
        ResponseStatusException denied = new ResponseStatusException(HttpStatus.UNAUTHORIZED, "请通过网关登录");
        if (headers.size() != 1) {
            throw denied;
        }
        try {
            Jwt jwt = decoder.decode(headers.getFirst());
            if (!path.equals(jwt.getClaimAsString("path")) || !method.equals(jwt.getClaimAsString("method"))
                    || !jwt.getExpiresAt().isAfter(jwt.getIssuedAt())) {
                throw denied;
            }
            IdentityTokens.Principal principal = IdentityTokens.principal(jwt);
            if (principal.anonymous()) {
                if (!RoutePolicy.mediaPlayback(method, path) && !RoutePolicy.videoChannel(method, path)) {
                    throw denied;
                }
            } else {
                if (!"user".equals(jwt.getClaimAsString("kind"))) {
                    throw denied;
                }
                request.setAttribute("mediaAdmin", principal.roles().contains("2"));
                request.setAttribute("mediaOwner", Long.parseLong(principal.userId()));
            }
            return true;
        } catch (JwtException | IllegalArgumentException invalid) {
            throw denied;
        }
    }
}
