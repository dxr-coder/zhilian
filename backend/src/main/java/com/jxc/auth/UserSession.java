package com.jxc.auth;

/**
 * 功能：登录会话（JWT 解析后的当前用户）。
 * 数据流向：JwtService.parse(token) → UserSession → AuthContext ThreadLocal → Controller 取 actor/role。
 * 数据形状示例：username=admin, role=ADMIN。
 */

/** 当前请求的用户身份（从 JWT 解出，不再信前端传的 actor）。 */
public record UserSession(String username, Role role) {
}
