package com.easyjob.config;

import com.easyjob.interceptor.JwtInterceptor;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.ResourceHandlerRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;
import org.springframework.scheduling.concurrent.ThreadPoolTaskExecutor;

/**
 * Web配置类
 * 注册拦截器
 */
@Configuration
public class WebMvcConfig implements WebMvcConfigurer {
    @org.springframework.context.annotation.Bean
    public org.springframework.scheduling.concurrent.ThreadPoolTaskExecutor mvcStreamExecutor() {
        ThreadPoolTaskExecutor executor = new org.springframework.scheduling.concurrent.ThreadPoolTaskExecutor();
        executor.setCorePoolSize(8); executor.setMaxPoolSize(32); executor.setQueueCapacity(64);
        executor.setThreadNamePrefix("mvc-stream-"); executor.initialize(); return executor;
    }

    @Override public void configureAsyncSupport(org.springframework.web.servlet.config.annotation.AsyncSupportConfigurer configurer) {
        configurer.setTaskExecutor(mvcStreamExecutor());
        configurer.setDefaultTimeout(330000);
    }

    @Autowired
    private JwtInterceptor jwtInterceptor;

    /**
     * 文件上传路径
     */
    @Value("${file.upload.path}")
    private String uploadPath;

    /**
     * 配置静态资源访问
     * 将 /uploads/** 映射到本地文件系统
     */
    @Override
    public void addResourceHandlers(ResourceHandlerRegistry registry) {
        // 配置上传文件的访问路径
        registry.addResourceHandler("/uploads/**")
                .addResourceLocations("file:" + uploadPath + "/");
    }

    @Override
    public void addInterceptors(InterceptorRegistry registry) {
        registry.addInterceptor(jwtInterceptor)
                // 拦截所有请求
                .addPathPatterns("/**")
                .excludePathPatterns("/actuator/health")
                // 排除登录接口
                .excludePathPatterns("/api/auth/**")
                // Dedicated service-key authentication inside this exact endpoint.
                .excludePathPatterns("/internal/agent/drafts", "/internal/agent/drafts/**")
                .excludePathPatterns("/internal/agent/ready")
                .excludePathPatterns("/internal/excel/community-daily", "/internal/excel/job-finished", "/internal/excel/ready",
                        "/internal/excel/datasets/query", "/internal/excel/datasets/purge")
                .excludePathPatterns("/internal/search-index/**")
                .excludePathPatterns("/api/user/space/**")
                .excludePathPatterns("/test/**")
                // 排除文章详情（公开看）
                .excludePathPatterns("/api/article/list") // 文章列表
                .excludePathPatterns("/api/article/detail/**")
                .excludePathPatterns("/api/article/*/view")
                .excludePathPatterns("/api/article/recommend", "/api/recommendation/feed") // 推荐文章（未登录返回热门）
                .excludePathPatterns("/api/article/user/*") // 个人空间的已发布文章列表（只含公开字段）
                .excludePathPatterns("/api/category/list") // 首页分类导航
                .excludePathPatterns("/api/comment/list")// 评论
                .excludePathPatterns("/api/comment/replies")
                .excludePathPatterns("/api/comment/thread")
                .excludePathPatterns("/api/comment/quotes")
                .excludePathPatterns("/api/comment/quote-markers")
                // 排除搜索接口（公开）
                .excludePathPatterns("/api/search/**")
                // 排除静态资源（所有HTML、CSS、JS文件）
                .excludePathPatterns("/**/*.html")
                .excludePathPatterns("/**/*.css")
                .excludePathPatterns("/**/*.js")
                .excludePathPatterns("/**/*.png")
                .excludePathPatterns("/**/*.jpg")
                .excludePathPatterns("/**/*.jpeg")
                .excludePathPatterns("/**/*.gif")
                .excludePathPatterns("/**/*.ico")
                // 排除上传文件访问
                .excludePathPatterns("/uploads/**")
                // 排除根路径
                .excludePathPatterns("/");
    }
}
