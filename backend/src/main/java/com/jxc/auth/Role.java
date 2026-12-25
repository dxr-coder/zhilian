package com.jxc.auth;

/**
 * 功能：RBAC 角色枚举（viewer &lt; operator &lt; admin）。
 * 数据流向：JWT payload.role → AuthContext.require(minRole) 比较 rank。
 * 数据形状：role 字符串 "VIEWER"|"OPERATOR"|"ADMIN"，rank 1/2/3。
 */

/** 角色等级：数值越大权限越高。 */
public enum Role {
    VIEWER(1),    // 只读 + 问数
    OPERATOR(2),  // 业务写：建单/出库/入库
    ADMIN(3);     // 审批、改配置、审计全量

    private final int rank;

    Role(int rank) {
        this.rank = rank;
    }

    public int rank() {
        return rank;
    }

    public static Role parse(String raw) {
        if (raw == null || raw.isBlank()) {
            return VIEWER;
        }
        return Role.valueOf(raw.trim().toUpperCase());
    }

    /** 当前角色是否 >= 要求的最低角色。 */
    public boolean atLeast(Role min) {
        return this.rank >= min.rank;
    }
}
