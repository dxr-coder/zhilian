package com.jxc.api;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.jxc.auth.AuthContext;
import com.jxc.common.RedisCacheService;
import com.jxc.common.Result;
import com.jxc.stock.StockService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.web.bind.annotation.*;

import java.time.Duration;
import java.util.Map;

/**
 * 功能：库存查询接口（只读）+ Redis 读缓存（工程项 A）。
 * 数据流向：GET /api/stock/{id} → cache:stock:{id}@{wh}
 *   命中（含空值"NULL"防穿透）→ 直接返回；未命中 → 抢锁重建（互斥锁）→ 查库回填 EX 60
 *   Redis 挂 → 降级直查 DB（业务不挂）
 * 写路径（StockService）已挂先更DB删缓存 + 删除失败后台重试。
 */
@RestController
@RequestMapping("/api/stock")
public class StockController {
    private static final Logger log = LoggerFactory.getLogger(StockController.class);
    private static final ObjectMapper MAPPER = new ObjectMapper();

    private final StockService stock;
    private final RedisCacheService cache;

    public StockController(StockService stock, RedisCacheService cache) {
        this.stock = stock;
        this.cache = cache;
    }

    @GetMapping("/{productId}")
    public Result<Map<String, Object>> get(@PathVariable Long productId,
                                           @RequestParam(defaultValue = "MAIN") String warehouse) {
        AuthContext.requireLogin();
        String key = cache.stockKey(productId, warehouse);

        // 1. 读缓存：空值命中 → 直接 404（防穿透，恶意 id 打不到库）
        String cached = cache.get(key);
        if ("NULL".equals(cached)) {
            return Result.fail(404, "库存不存在");
        }
        if (cached != null) {
            try {
                @SuppressWarnings("unchecked")
                Map<String, Object> hit = MAPPER.readValue(cached, Map.class);
                return Result.ok(hit);
            } catch (Exception parse) {
                log.debug("缓存解析失败回源: {}", parse.getMessage());
            }
        }

        // 2. 未命中 → 互斥锁重建：抢到的查库回填，没抢到的稍后重读
        String lockKey = key + ":lock";
        if (cache.tryLock(lockKey)) {
            try {
                Map<String, Object> row = stock.get(productId, warehouse);
                try {
                    cache.set(key, MAPPER.writeValueAsString(row), Duration.ofSeconds(60));
                } catch (Exception e) {
                    log.debug("回填失败(不影响返回): {}", e.getMessage());
                }
                return Result.ok(row);
            } finally {
                cache.unlock(lockKey);
            }
        }
        // 没抢到锁：等 50ms 重读一次，仍没有就直查库兜底（宁可多查不卡用户）
        cache.waitFor(50);
        String again = cache.get(key);
        if (again != null && !"NULL".equals(again)) {
            try {
                @SuppressWarnings("unchecked")
                Map<String, Object> hit = MAPPER.readValue(again, Map.class);
                return Result.ok(hit);
            } catch (Exception ignore) {
                // fallthrough
            }
        }
        return Result.ok(stock.get(productId, warehouse));
    }

    /** 全仓库存（分仓视图）。 */
    @GetMapping
    public Result<?> listAll() {
        AuthContext.requireLogin();
        return Result.ok(stock.listAll());
    }

    @GetMapping("/alerts/low")
    public Result<?> low() {
        AuthContext.requireLogin();
        return Result.ok(stock.belowSafety());
    }
}
