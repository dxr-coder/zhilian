package com.jxc.common;

/**
 * 功能：限流（工程项 B）——Redis INCR 固定窗口优先，Redis 挂了降级内存窗口；超限 429。
 * 数据流向：请求 → INCR rl:{ip}|{cat}（EX 60）→ >limit 写 429 JSON
 *          Redis 不可用 → 退化为进程内 ConcurrentHashMap 计数（多机下弱化为单机限流）
 * 数据形状：429 {code:429,msg:"请求过于频繁，请稍后再试"}
 * 面试点：为什么不用令牌桶滑动窗口？——固定窗口实现简单、够用；Redis INCR 天然原子。
 */
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.time.Duration;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicInteger;

@Component
@Order(Ordered.HIGHEST_PRECEDENCE + 10)
public class RateLimitFilter extends OncePerRequestFilter {
    private static final Logger log = LoggerFactory.getLogger(RateLimitFilter.class);

    /** application.yml rate-limit.* 真实生效（原硬编码导致配置为死项）；压测可 RATE_LIMIT_ENABLED=false 关闭 */
    @Value("${rate-limit.enabled:true}")
    private boolean enabled;
    @Value("${rate-limit.login-per-minute:10}")
    private int loginLimit;
    @Value("${rate-limit.api-per-minute:120}")
    private int apiLimit;

    private final StringRedisTemplate redis;
    /** 窗口起始毫秒 → 计数（Redis 降级用） */
    private final Map<String, Window> counters = new ConcurrentHashMap<>();
    private volatile boolean redisUp = true;

    public RateLimitFilter(StringRedisTemplate redis) {
        this.redis = redis;
    }

    private static final class Window {
        volatile long start;
        final AtomicInteger count = new AtomicInteger();
    }

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        if (!enabled) {
            return true;
        }
        String uri = request.getRequestURI();
        return "OPTIONS".equalsIgnoreCase(request.getMethod())
                || uri.startsWith("/actuator")
                || uri.equals("/error");
    }

    @Override
    protected void doFilterInternal(HttpServletRequest req, HttpServletResponse res, FilterChain chain)
            throws ServletException, IOException {
        String uri = req.getRequestURI();
        int limit = uri.contains("/auth/login") ? loginLimit : apiLimit;
        String cat = uri.contains("/auth/login") ? "login" : "api";
        String key = clientIp(req) + "|" + cat;
        if (overLimit(key, limit)) {
            // D4 脱敏：日志只记掩码 IP（限流计数键仍用完整 IP，仅日志侧打码）
            log.warn("rate limit hit ip={} uri={} limit={}", maskIp(clientIp(req)), uri, limit);
            res.setStatus(429);
            res.setContentType("application/json;charset=UTF-8");
            res.getWriter().write("{\"code\":429,\"msg\":\"请求过于频繁，请稍后再试\",\"data\":null}");
            return;
        }
        chain.doFilter(req, res);
    }

    /** Redis INCR 优先（多机共享计数）；异常降级内存窗口。 */
    boolean overLimit(String key, int limit) {
        try {
            String rk = "rl:" + key;
            Long c = redis.opsForValue().increment(rk);
            redisUp = true;
            if (c != null && c == 1L) {
                redis.expire(rk, Duration.ofSeconds(60));
            }
            return c != null && c > limit;
        } catch (Exception e) {
            if (redisUp) {
                log.warn("redis 限流不可用，降级内存窗口: {}", e.getMessage());
            }
            redisUp = false;
            return inMemoryOverLimit(key, limit);
        }
    }

    private boolean inMemoryOverLimit(String key, int limit) {
        long now = System.currentTimeMillis();
        Window w = counters.compute(key, (k, old) -> {
            if (old == null || now - old.start > 60_000L) {
                Window n = new Window();
                n.start = now;
                return n;
            }
            return old;
        });
        int c = w.count.incrementAndGet();
        if (counters.size() > 10_000) {
            counters.entrySet().removeIf(e -> now - e.getValue().start > 60_000L);
        }
        return c > limit;
    }

    private static String clientIp(HttpServletRequest req) {
        String xff = req.getHeader("X-Forwarded-For");
        if (xff != null && !xff.isBlank()) {
            return xff.split(",")[0].trim();
        }
        return req.getRemoteAddr();
    }

    /** D4 日志脱敏：IPv4 末段打码（192.168.1.* → 192.168.1.*），IPv6 只留前两组。 */
    static String maskIp(String ip) {
        if (ip == null || ip.isEmpty()) {
            return "-";
        }
        if (ip.contains(".")) {
            int i = ip.lastIndexOf('.');
            return i > 0 ? ip.substring(0, i) + ".*" : "*";
        }
        if (ip.contains(":")) {
            String[] parts = ip.split(":");
            return parts.length >= 2 ? parts[0] + ":" + parts[1] + ":***" : "***";
        }
        return "***";
    }
}
