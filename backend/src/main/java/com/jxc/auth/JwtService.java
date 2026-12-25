package com.jxc.auth;

/**
 * 功能：HS256 JWT 签发/校验（无三方依赖，JDK 自带 HMAC）。
 * 数据流向：login 校验密码 → issue(username,role) → Authorization: Bearer token → AuthFilter.parse → UserSession。
 * 数据形状：token=base64url(header).base64url(payload).base64url(hmac)；
 *          payload 含 sub/role/exp。
 */

import com.jxc.common.BizException;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.stereotype.Service;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Base64;
import java.util.HexFormat;
import java.util.Map;

/**
 * 极简 JWT（HS256）。生产可换 jjwt/nimbus；这里零依赖便于讲清原理：
 * header.payload 签名，篡改任一段 HMAC 校验失败。
 */
@Service
public class JwtService {
    private static final Base64.Encoder B64 = Base64.getUrlEncoder().withoutPadding();
    private static final Base64.Decoder B64D = Base64.getUrlDecoder();

    private final String secret;
    private final long ttlSeconds;

    public JwtService(@Value("${jxc.jwt-secret}") String secret,
                      @Value("${jxc.jwt-ttl-seconds:86400}") long ttlSeconds) {
        if (secret == null || secret.length() < 16) {
            throw new IllegalStateException("jxc.jwt-secret 至少 16 字符");
        }
        this.secret = secret;
        this.ttlSeconds = ttlSeconds;
    }

    /** token 签名有效期（登出黑名单 TTL 对齐用）。 */
    public long ttlSeconds() {
        return ttlSeconds;
    }

    /** A1：BCrypt 加盐慢哈希（每口令独立盐，成本因子10）。 */
    private static final BCryptPasswordEncoder BCRYPT = new BCryptPasswordEncoder(10);

    /** 密码哈希：BCrypt。旧 SHA-256("jxc:"+raw) 仅用于存量校验迁移，见 passwordMatches。 */
    public static String hashPassword(String raw) {
        return BCRYPT.encode(raw);
    }

    /**
     * 校验密码并识别算法：$2x$ 开头走 BCrypt；64位hex走遗留 SHA-256（登录成功后由
     * 调用方回写 BCrypt 完成滚动迁移——存量库无缝升级，无需停机刷库）。
     * @return true=匹配
     */
    public static boolean passwordMatches(String raw, String stored) {
        if (stored == null || stored.isEmpty()) {
            return false;
        }
        if (stored.startsWith("$2a$") || stored.startsWith("$2b$") || stored.startsWith("$2y$")) {
            return BCRYPT.matches(raw, stored);
        }
        // 遗留 SHA-256 路径（常量时间比较）
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] d = md.digest(("jxc:" + raw).getBytes(StandardCharsets.UTF_8));
            String legacy = HexFormat.of().formatHex(d);
            return MessageDigest.isEqual(legacy.getBytes(StandardCharsets.UTF_8),
                    stored.getBytes(StandardCharsets.UTF_8));
        } catch (Exception e) {
            return false;
        }
    }

    /** 存量哈希是否为旧算法（登录匹配成功后据此回写 BCrypt）。 */
    public static boolean isLegacyHash(String stored) {
        return stored != null && !stored.startsWith("$2");
    }

    public String issue(String username, Role role) {
        try {
            long exp = System.currentTimeMillis() / 1000 + ttlSeconds;
            // jti 随机数：同秒多次登录也签出不同 token（否则登出吊销会误伤同秒的另一张票）
            String jti = java.util.UUID.randomUUID().toString();
            String header = b64("{\"alg\":\"HS256\",\"typ\":\"JWT\"}");
            String payload = b64("{\"sub\":\"" + username + "\",\"role\":\"" + role.name()
                    + "\",\"jti\":\"" + jti + "\",\"exp\":" + exp + "}");
            String sig = b64(hmac(header + "." + payload));
            return header + "." + payload + "." + sig;
        } catch (Exception e) {
            throw new IllegalStateException("签发 token 失败", e);
        }
    }

    /** 解析并校验 token；失败抛 401。 */
    public UserSession parse(String token) {
        try {
            String[] parts = token.split("\\.");
            if (parts.length != 3) {
                throw new IllegalArgumentException("bad token");
            }
            String expect = b64(hmac(parts[0] + "." + parts[1]));
            if (!MessageDigest.isEqual(expect.getBytes(StandardCharsets.UTF_8),
                    parts[2].getBytes(StandardCharsets.UTF_8))) {
                throw new IllegalArgumentException("bad signature");
            }
            Map<String, Object> payload = parseJson(new String(B64D.decode(parts[1]), StandardCharsets.UTF_8));
            long exp = ((Number) payload.get("exp")).longValue();
            if (exp < System.currentTimeMillis() / 1000) {
                throw new IllegalArgumentException("token expired");
            }
            String sub = String.valueOf(payload.get("sub"));
            Role role = Role.parse(String.valueOf(payload.get("role")));
            return new UserSession(sub, role);
        } catch (BizException e) {
            throw e;
        } catch (Exception e) {
            throw new BizException(401, "登录态无效或已过期");
        }
    }

    private String hmac(String data) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
        return B64.encodeToString(mac.doFinal(data.getBytes(StandardCharsets.UTF_8)));
    }

    private static String b64(String s) {
        return B64.encodeToString(s.getBytes(StandardCharsets.UTF_8));
    }

    /** 只解析本服务签发的扁平 JSON（sub/role/exp），避免引入 Jackson 依赖面。 */
    private static Map<String, Object> parseJson(String json) {
        // 极简提取：{"sub":"admin","role":"ADMIN","exp":123}
        java.util.HashMap<String, Object> m = new java.util.HashMap<>();
        java.util.regex.Matcher mSub = java.util.regex.Pattern.compile("\"sub\"\\s*:\\s*\"([^\"]+)\"").matcher(json);
        java.util.regex.Matcher mRole = java.util.regex.Pattern.compile("\"role\"\\s*:\\s*\"([^\"]+)\"").matcher(json);
        java.util.regex.Matcher mExp = java.util.regex.Pattern.compile("\"exp\"\\s*:\\s*(\\d+)").matcher(json);
        if (!mSub.find() || !mRole.find() || !mExp.find()) {
            throw new IllegalArgumentException("bad payload");
        }
        m.put("sub", mSub.group(1));
        m.put("role", mRole.group(1));
        m.put("exp", Long.parseLong(mExp.group(1)));
        return m;
    }
}
