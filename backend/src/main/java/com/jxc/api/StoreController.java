package com.jxc.api;

import com.jxc.common.Result;
import com.jxc.mapper.StoreMapper;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/** 门店组织接口。数据流向：列表 → store 表。 */
@RestController
@RequestMapping("/api/store")
public class StoreController {
    private final StoreMapper stores;

    public StoreController(StoreMapper stores) {
        this.stores = stores;
    }

    @GetMapping
    public Result<List<Map<String, Object>>> list() {
        com.jxc.auth.AuthContext.requireLogin();
        return Result.ok(stores.selectStores());
    }

    @GetMapping("/{id}")
    public Result<Map<String, Object>> get(@PathVariable long id) {
        com.jxc.auth.AuthContext.requireLogin();
        List<Map<String, Object>> rows = stores.selectStoreById(id);
        if (rows.isEmpty()) {
            return Result.fail(404, "门店不存在");
        }
        return Result.ok(rows.get(0));
    }
}
