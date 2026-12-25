package com.jxc.common;

import org.springframework.context.annotation.Configuration;
import org.springframework.web.servlet.config.annotation.CorsRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

/**
 * 功能：CORS——本地静态页（file:// / null / localhost）可带 Authorization 调 API。
 * 数据流向：浏览器 preflight OPTIONS → 放行；简单请求带 Bearer 进 AuthFilter。
 * 注意：演示期放开 origin，但**不启用 Cookie 凭证**（JWT 走 Authorization 头）。
 */
@Configuration
public class CorsConfig implements WebMvcConfigurer {
    @Override
    public void addCorsMappings(CorsRegistry registry) {
        registry.addMapping("/**")
                .allowedOriginPatterns("*")
                .allowedMethods("GET", "POST", "PUT", "DELETE", "OPTIONS")
                .allowedHeaders("*")
                .exposedHeaders("X-Request-Id")
                .allowCredentials(false)
                .maxAge(3600);
    }
}
