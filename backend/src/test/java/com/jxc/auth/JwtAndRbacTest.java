package com.jxc.auth;

import com.jxc.JxcApplication;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.ActiveProfiles;

import static org.junit.jupiter.api.Assertions.*;

/**
 * 功能：JWT 签发/校验 + 角色等级比较。
 * 数据流向：issue(admin) → parse → 同用户；篡改 token → 401；viewer rank < operator。
 */
@SpringBootTest(classes = JxcApplication.class)
@ActiveProfiles("test")
class JwtAndRbacTest {

    @Autowired
    private JwtService jwt;

    @Test
    void issueAndParse_roundtrip() {
        String token = jwt.issue("admin", Role.ADMIN);
        UserSession s = jwt.parse(token);
        assertEquals("admin", s.username());
        assertEquals(Role.ADMIN, s.role());
    }

    @Test
    void tamperedToken_rejected() {
        String token = jwt.issue("admin", Role.ADMIN);
        String bad = token.substring(0, token.length() - 2) + "xx";
        assertThrows(Exception.class, () -> jwt.parse(bad));
    }

    @Test
    void roleOrder() {
        assertTrue(Role.ADMIN.atLeast(Role.OPERATOR));
        assertTrue(Role.OPERATOR.atLeast(Role.VIEWER));
        assertFalse(Role.VIEWER.atLeast(Role.OPERATOR));
        assertEquals(1, Role.VIEWER.rank());
        assertEquals(3, Role.ADMIN.rank());
    }

    @Test
    void passwordHash_bcryptRoundtrip() {
        // A1：BCrypt 加盐——同口令两次哈希不同（盐不同），但都能校验通过
        String h1 = JwtService.hashPassword("admin123");
        String h2 = JwtService.hashPassword("admin123");
        assertTrue(h1.startsWith("$2"));
        assertNotEquals(h1, h2);
        assertTrue(JwtService.passwordMatches("admin123", h1));
        assertTrue(JwtService.passwordMatches("admin123", h2));
        assertFalse(JwtService.passwordMatches("admin124", h1));
        assertFalse(JwtService.isLegacyHash(h1));
        // 与 V1 迁移种子一致（BCrypt 校验）
        assertTrue(JwtService.passwordMatches("admin123",
                "$2b$10$FrYrflBUByajl7MyhBfUcOT/NdY9/7MLXkR2pdQtjLnoEWMsDDxg."));
    }

    @Test
    void passwordHash_legacySha256_stillMatches() {
        // A1 滚动迁移：存量 SHA-256 哈希仍可校验（登录成功后回写 BCrypt）
        String legacy = "44ea28f6f61086f47b9c35eaa4d295e4f133ddc1e505c37b852e83a94089497e";
        assertTrue(JwtService.isLegacyHash(legacy));
        assertTrue(JwtService.passwordMatches("admin123", legacy));
        assertFalse(JwtService.passwordMatches("wrong", legacy));
    }
}
