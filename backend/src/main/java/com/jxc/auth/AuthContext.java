package com.jxc.auth;

/**
 * 功能：当前请求用户上下文（ThreadLocal），Controller 用 require() 取身份并做 RBAC。
 * 数据流向：AuthFilter 写入 → AuthContext.require(Role.OPERATOR) → UserSession 或抛 401/403。
 * 数据形状：UserSession(username=admin, role=ADMIN)。
 */

import com.jxc.common.BizException;

/** 线程级登录上下文（Filter 写入/清理）。 */
public final class AuthContext {
    private static final ThreadLocal<UserSession> CUR = new ThreadLocal<>();

    private AuthContext() {
    }

    public static void set(UserSession s) {
        CUR.set(s);
    }

    public static void clear() {
        CUR.remove();
    }

    public static UserSession current() {
        return CUR.get();
    }

    /**
     * 要求已登录且角色 ≥ min。
     * @throws BizException 401 未登录 / 403 角色不足
     */
    public static UserSession require(Role min) {
        UserSession s = CUR.get();
        if (s == null) {
            throw new BizException(401, "未登录");
        }
        if (!s.role().atLeast(min)) {
            throw new BizException(403, "角色不足: 需要 " + min.name() + "，当前 " + s.role().name());
        }
        return s;
    }

    /** 已登录即可（viewer 起）。 */
    public static UserSession requireLogin() {
        return require(Role.VIEWER);
    }
}
