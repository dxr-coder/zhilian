package com.jxc.store;

import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.auth.UserSession;
import com.jxc.mapper.StoreMapper;
import org.springframework.stereotype.Component;

/**
 * 功能：门店行级权限——当前用户的门店范围（批次④）。
 * 数据流向：JWT 用户名 → sys_user.store_id → 列表 WHERE / 问数 store_id 下发
 * 规则：ADMIN 或未绑定门店 → null（看全部）；绑定门店 → 只看本店行。
 * 数据形状：currentStoreId() = 3L | null
 */
@Component
public class StoreScope {
    private final StoreMapper users;

    public StoreScope(StoreMapper users) {
        this.users = users;
    }

    /** 当前用户可见的门店 id；null=不限（ADMIN 或未绑定）。 */
    public Long currentStoreId() {
        UserSession s = AuthContext.current();
        if (s == null || s.role() == Role.ADMIN) {
            return null;
        }
        // MyBatis 标量查询：无行返回 null（原 JdbcTemplate 返回空 list）
        return users.selectStoreIdByUsername(s.username());
    }
}
