package com.jxc.auth;

/**
 * 功能：JWT 认证过滤器——解析 Authorization: Bearer，写入 AuthContext。
 * 数据流向：请求 → 读 header → JwtService.parse → AuthContext.set → 放行；失败写 401 JSON。
 *          白名单：/api/auth/login、/error 直接放行。
 * 数据形状：401 响应 code=401, msg=未登录。
 */

import com.jxc.common.BizException;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HexFormat;

/** 每个请求解析一次 JWT；业务 Controller 只信 AuthContext，不信 body 里的 actor。 */
@Component
public class AuthFilter extends OncePerRequestFilter {
    private final JwtService jwt;
    private final String serviceToken;
    private final StringRedisTemplate redis;

    public AuthFilter(JwtService jwt,
                      StringRedisTemplate redis,
                      @org.springframework.beans.factory.annotation.Value("${jxc.service-token:}") String serviceToken) {
        this.jwt = jwt;
        this.redis = redis;
        this.serviceToken = serviceToken == null ? "" : serviceToken;
    }

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        String uri = request.getRequestURI();
        if ("OPTIONS".equalsIgnoreCase(request.getMethod())) {
            return true; // CORS preflight 不鉴权
        }
        return uri.equals("/api/auth/login")
                || uri.equals("/error")
                || uri.startsWith("/actuator")
                || uri.startsWith("/swagger-ui")
                || uri.startsWith("/v3/api-docs");
    }

    @Override
    protected void doFilterInternal(HttpServletRequest req, HttpServletResponse res, FilterChain chain)
            throws ServletException, IOException {
        try {
            String auth = req.getHeader("Authorization");
            if (auth != null && auth.startsWith("Bearer ")) {
                String token = auth.substring(7).trim();
                UserSession s = jwt.parse(token);
                // A3 登出吊销：黑名单命中 → 401；Redis 挂 → 降级放行（与全站降级哲学一致）
                try {
                    Boolean revoked = redis.hasKey("auth:bl:" + sha256Hex(token));
                    if (Boolean.TRUE.equals(revoked)) {
                        throw new BizException(401, "登录态已注销");
                    }
                } catch (BizException e) {
                    throw e;
                } catch (Exception ignore) {
                    // redis 不可用：放行
                }
                AuthContext.set(s);
                req.setAttribute("user", s);
            } else if (!serviceToken.isEmpty()
                    && serviceToken.equals(req.getHeader("X-Service-Token"))
                    && "GET".equalsIgnoreCase(req.getMethod())) {
                // AI 服务 S2S：仅 GET 只读；角色固定 VIEWER（POST/写/审批不认此令牌）
                UserSession s = new UserSession("ai-service", Role.VIEWER);
                AuthContext.set(s);
                req.setAttribute("user", s);
            }
            chain.doFilter(req, res);
        } catch (BizException e) {
            writeJson(res, e.getCode(), e.getMessage());
        } catch (Exception e) {
            writeJson(res, 401, "登录态无效");
        } finally {
            AuthContext.clear();
        }
    }

    private static String sha256Hex(String s) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(md.digest(s.getBytes(StandardCharsets.UTF_8)));
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    private void writeJson(HttpServletResponse res, int code, String msg) throws IOException {
        res.setStatus(code == 401 ? 401 : code == 403 ? 403 : 400);
        res.setContentType("application/json;charset=UTF-8");
        res.getWriter().write("{\"code\":" + code + ",\"msg\":\"" + escape(msg) + "\",\"data\":null}");
    }

    private static String escape(String s) {
        return s == null ? "" : s.replace("\\", "\\\\").replace("\"", "\\\"");
    }
}
