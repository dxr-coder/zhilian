package com.jxc.api;

import com.jxc.auth.AuthContext;
import com.jxc.common.Result;
import com.jxc.hot.HotService;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/** 热销榜接口：GET /api/hot/products?n=10（ZSet score=销量，降级按流水）。 */
@RestController
@RequestMapping("/api/hot")
public class HotController {
    private final HotService hot;

    public HotController(HotService hot) {
        this.hot = hot;
    }

    @GetMapping("/products")
    public Result<List<Map<String, Object>>> top(
            @RequestParam(defaultValue = "10") int n) {
        AuthContext.requireLogin();
        return Result.ok(hot.top(Math.min(Math.max(n, 1), 20)));
    }
}
