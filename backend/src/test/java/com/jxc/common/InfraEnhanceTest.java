package com.jxc.common;

import com.jxc.JxcApplication;
import com.jxc.api.AuditController;
import com.jxc.api.StockController;
import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.auth.UserSession;
import com.jxc.stock.StockService;
import com.jxc.ws.StockAlertPublisher;
import com.jxc.ws.StockAlertWs;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;

import java.time.Duration;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

/**
 * 功能：工程项 A-D——缓存读降级 / 写后删缓存 / 限流 / 审计过滤 / WS 广播。
 * Redis 在线与离线都必须绿（降级路径是一等公民）。
 */
@SpringBootTest(classes = JxcApplication.class)
@ActiveProfiles("test")
class InfraEnhanceTest {

    @Autowired
    private StockController stockApi;

    @Autowired
    private RedisCacheService cache;

    @Autowired
    private StockService stock;

    @Autowired
    private RateLimitFilter rateLimit;

    @Autowired
    private AuditService audit;

    @Autowired
    private AuditController auditApi;

    @Autowired
    private StockAlertPublisher alerter;

    @Autowired
    private JdbcTemplate jdbc;

    @BeforeEach
    void login() {
        AuthContext.set(new UserSession("tester", Role.ADMIN));
    }

    @AfterEach
    void logout() {
        AuthContext.clear();
    }

    @Test
    void stockRead_throughCacheOrDegrade() {
        // 读接口：Redis 在 → 命中缓存；Redis 挂 → 降级直查库；两条路都必须返回真数
        var r1 = stockApi.get(1L, "MAIN");
        assertEquals(0, r1.code());
        Map<String, Object> row = r1.data();
        assertNotNull(row.get("qty"));
        // 二次读：走缓存或再次降级，仍一致
        var r2 = stockApi.get(1L, "MAIN");
        assertEquals(0, r2.code());
        assertEquals(String.valueOf(row.get("qty")),
                String.valueOf(r2.data().get("qty")));
    }

    @Test
    void writeEvictsCache_andNeverThrows() {
        String key = cache.stockKey(1L, "MAIN");
        cache.set(key, "{\"stale\":true}", Duration.ofSeconds(30));
        // 写路径：扣再补（净变化0），必须触发删缓存且不抛
        Map<String, Object> st = stock.get(1L, "MAIN");
        long v = ((Number) st.get("version")).longValue();
        int q = ((Number) st.get("qty")).intValue();
        if (q > 0) {
            stock.deductWithVersion(1L, "MAIN", 1, v, "TEST", "EVICT");
            stock.receive(1L, "MAIN", 1, "TEST", "EVICT");
        }
        // Redis 在 → key 已删（get 返回 null）；Redis 挂 → get 也是 null（降级）。两者同断言。
        assertNull(cache.get(key), "写后缓存必须被删（或 Redis 不可用读不到）");
    }

    @Test
    void rateLimit_redisCounter_orMemoryFallback() {
        String key = "test-ip|api";
        // 前 limit 次不拦，第 limit+1 次拦（Redis 或内存实现语义一致）
        for (int i = 0; i < 120; i++) {
            assertFalse(rateLimit.overLimit(key, 120), "第 " + (i + 1) + " 次不应拦");
        }
        assertTrue(rateLimit.overLimit(key, 120), "第 121 次必须 429");
    }

    @Test
    void auditFilter_byActorAndAction() {
        String marker = "AUD-FILTER-" + (System.nanoTime() % 100000);
        audit.write(marker, "TEST_ACTION", "t", "id-1", null, "x");
        try {
            List<Map<String, Object>> byActor = audit.recent(50, marker, null);
            assertTrue(byActor.stream().anyMatch(r -> marker.equals(r.get("actor"))));
            List<Map<String, Object>> byAction = audit.recent(50, null, "TEST_ACTION");
            assertTrue(byAction.stream().anyMatch(r -> marker.equals(r.get("actor"))));
            List<Map<String, Object>> none = audit.recent(50, "不存在的操作者xyz", null);
            assertTrue(none.isEmpty());
            // Controller 透传
            assertEquals(0, auditApi.recent(50, marker, null).code());
        } finally {
            jdbc.update("DELETE FROM audit_log WHERE actor=?", marker);
        }
    }

    @Test
    void wsBroadcast_andLowStockPush_noThrow() {
        // 无会话时广播静默返回
        assertDoesNotThrow(() -> StockAlertWs.broadcast("{\"type\":\"TEST\"}"));
        assertEquals(0, StockAlertWs.online());
        // 低库存检查：把 SKU-001 临时压到安全线下 → 应推送并落通知；恢复原值
        Long pid = jdbc.queryForObject("SELECT id FROM product WHERE sku='SKU-001'", Long.class);
        Map<String, Object> before = jdbc.queryForMap(
                "SELECT qty, version FROM stock WHERE product_id=? AND warehouse='MAIN'", pid);
        int origQty = ((Number) before.get("qty")).intValue();
        long origVer = ((Number) before.get("version")).longValue();
        try {
            jdbc.update("UPDATE stock SET qty=1, version=version+1 WHERE product_id=? "
                    + "AND warehouse='MAIN'", pid);
            alerter.checkAndPush(pid);
            Integer notif = jdbc.queryForObject(
                    "SELECT COUNT(*) FROM notification WHERE ntype='STOCK' "
                            + "AND title LIKE '%电饭煲%'", Integer.class);
            assertTrue(notif != null && notif > 0, "低库存必须落通知");
        } finally {
            jdbc.update("UPDATE stock SET qty=?, version=? WHERE product_id=? "
                    + "AND warehouse='MAIN'", origQty, origVer + 1, pid);
            jdbc.update("DELETE FROM notification WHERE ntype='STOCK' AND title LIKE '%电饭煲%' "
                    + "AND content LIKE '%安全线%'");
        }
    }
}
