package com.jxc.auth;

/**
 * 功能：登录接口 POST /api/auth/login。
 * 数据流向：{username,password} → sys_user 哈希比对 → JwtService.issue → {token,username,role}。
 * 数据形状：入参 username/password；出参 token/username/role。
 */

import com.jxc.common.BizException;
import com.jxc.common.Result;
import com.jxc.mapper.StoreMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/api/auth")
public class AuthController {
    private static final Logger log = LoggerFactory.getLogger(AuthController.class);

    private final StoreMapper users;
    private final JwtService jwt;
    private final StringRedisTemplate redis;

    public AuthController(StoreMapper users, JwtService jwt, StringRedisTemplate redis) {
        this.users = users;
        this.jwt = jwt;
        this.redis = redis;
    }

    public record LoginReq(String username, String password) {}

    @PostMapping("/login")
    public Result<Map<String, Object>> login(@RequestBody LoginReq req) {
        if (req.username() == null || req.password() == null) {
            throw BizException.badRequest("用户名/密码不能为空");
        }
        List<Map<String, Object>> rows = users.selectUserByUsername(req.username());
        if (rows.isEmpty()) {
            throw new BizException(401, "用户名或密码错误");
        }
        Map<String, Object> u = rows.get(0);
        String stored = String.valueOf(u.get("password_hash"));
        if (!JwtService.passwordMatches(req.password(), stored)) {
            throw new BizException(401, "用户名或密码错误");
        }
        // A1 滚动迁移：存量 SHA-256 校验通过后立即回写 BCrypt（无需停机刷库）
        if (JwtService.isLegacyHash(stored)) {
            users.updatePasswordHash(req.username(), JwtService.hashPassword(req.password()));
        }
        if (((Number) u.get("enabled")).intValue() != 1) {
            throw new BizException(403, "账号已停用");
        }
        Role role = Role.parse(String.valueOf(u.get("role")));
        String token = jwt.issue(req.username(), role);
        return Result.ok(Map.of(
                "token", token,
                "username", req.username(),
                "role", role.name()));
    }

    /**
     * A3 登出吊销：把当前 token 摘入 Redis 黑名单（TTL=签名有效期），
     * AuthFilter 后续请求查黑名单 → 401。Redis 挂 → 降级放行（与全站降级哲学一致）。
     */
    @PostMapping("/logout")
    public Result<Map<String, Object>> logout(
            @RequestHeader("Authorization") String authorization) {
        AuthContext.requireLogin();
        String token = authorization.startsWith("Bearer ")
                ? authorization.substring(7).trim() : authorization;
        try {
            redis.opsForValue().set("auth:bl:" + sha256Hex(token), "1",
                    java.time.Duration.ofSeconds(jwt.ttlSeconds()));
        } catch (Exception e) {
            log.warn("logout blacklist redis down: {}", e.getMessage());
        }
        return Result.ok(Map.of("revoked", true));
    }

    private static String sha256Hex(String s) {
        try {
            java.security.MessageDigest md = java.security.MessageDigest.getInstance("SHA-256");
            return java.util.HexFormat.of().formatHex(md.digest(s.getBytes(java.nio.charset.StandardCharsets.UTF_8)));
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    /** 当前登录态（前端刷新用）。 */
    @GetMapping("/me")
    public Result<Map<String, Object>> me() {
        UserSession s = AuthContext.requireLogin();
        return Result.ok(Map.of("username", s.username(), "role", s.role().name()));
    }
}
