package com.jxc.control;

import com.jxc.JxcApplication;
import com.jxc.api.SeckillController;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.auth.UserSession;
import com.jxc.seckill.SeckillService;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

/**
 * 功能：黑马移植①限时秒杀——Lua 抢资格 + Stream 异步落库 + 主库存扣减
 * 数据流向：grab → seckill.lua(0/1/2) → stream.seckill → Consumer → seckill_order + stock扣减
 * 前置：本地 Redis 6379 必须在跑（号牌/名单/流都在 Redis）。
 */
@SpringBootTest(classes = JxcApplication.class)
@ActiveProfiles("test")
class SeckillTest {

    @Autowired
    private SeckillController controller;

    @Autowired
    private SeckillService seckill;

    @Autowired
    private JdbcTemplate jdbc;

    private long actId;
    private long productId;
    private int stockBefore;

    @BeforeEach
    void setup() {
        AuthContext.set(new UserSession("tester", Role.OPERATOR));
        // 用 SKU-001 建一个「立即开始」的秒杀活动（stock=2：测号牌耗尽）
        productId = jdbc.queryForObject("SELECT id FROM product WHERE sku='SKU-001'", Long.class);
        stockBefore = jdbc.queryForObject(
                "SELECT qty FROM stock WHERE product_id=? AND warehouse='MAIN'",
                Integer.class, productId);
        String start = LocalDateTime.now().minusMinutes(5)
                .format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss"));
        String end = LocalDateTime.now().plusMinutes(30)
                .format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss"));
        jdbc.update("INSERT INTO seckill_activity(product_id, title, orig_price, seckill_price, "
                        + "stock, start_at, end_at, status) VALUES (?,?,?,?,?,?,?,'ACTIVE')",
                productId, "测试秒杀", new BigDecimal("299"), new BigDecimal("199"),
                2, start, end);
        actId = jdbc.queryForObject("SELECT MAX(id) FROM seckill_activity", Long.class);
        seckill.warmup(actId, 2, SeckillService.toLdt(end));
    }

    @AfterEach
    void cleanup() {
        AuthContext.clear();
        // 清理：流/号牌/名单/活动/秒杀单
        try {
            org.springframework.data.redis.core.StringRedisTemplate ignored = null;
        } catch (Exception ignore) {
        }
        jdbc.update("DELETE FROM seckill_order WHERE activity_id=?", actId);
        jdbc.update("DELETE FROM seckill_activity WHERE id=?", actId);
        try {
            org.springframework.data.redis.core.StringRedisTemplate redis =
                    seckillRedisTemplate();
            redis.delete(seckill.stockKey(actId));
            redis.delete(seckill.buyerKey(actId));
        } catch (Exception ignore) {
        }
    }

    private org.springframework.data.redis.core.StringRedisTemplate seckillRedisTemplate() {
        return redisTpl;
    }

    @Autowired
    private org.springframework.data.redis.core.StringRedisTemplate redisTpl;

    @Test
    void grab_flow() {
        // 1) 第一次抢 → 成功拿单号
        Map<String, Object> r1 = controller.grab(actId).data();
        assertEquals(0, r1.get("code"));
        assertNotNull(r1.get("order_no"));

        // 2) 同一人再抢 → 409「重复」（fail 无 data）
        var dup = controller.grab(actId);
        assertEquals(409, dup.code());
        assertTrue(dup.msg().contains("重复"), dup.msg());

        // 3) 另一人抢 → 成功（号牌还剩1）
        AuthContext.set(new UserSession("buyer2", Role.OPERATOR));
        Map<String, Object> r3 = controller.grab(actId).data();
        assertEquals(0, r3.get("code"));

        // 4) 第三个人 → 号牌耗尽 409「抢完」
        AuthContext.set(new UserSession("buyer3", Role.OPERATOR));
        var empty = controller.grab(actId);
        assertEquals(409, empty.code());
        assertTrue(empty.msg().contains("抢完"), empty.msg());

        // 5) Stream 异步落库：轮询等 Consumer 消费（2条成功消息）
        String orderNo = String.valueOf(r1.get("order_no"));
        boolean fulfilled = false;
        for (int i = 0; i < 40; i++) {
            Integer n = jdbc.queryForObject(
                    "SELECT COUNT(*) FROM seckill_order WHERE activity_id=? AND status='CREATED'",
                    Integer.class, actId);
            if (n != null && n >= 2) {
                fulfilled = true;
                break;
            }
            try {
                Thread.sleep(250);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        }
        assertTrue(fulfilled, "Stream 消费者应异步落库 2 笔秒杀单");

        // 6) 主库存被真扣 2（资格只是号牌，账本必须扣）
        int stockAfter = jdbc.queryForObject(
                "SELECT qty FROM stock WHERE product_id=? AND warehouse='MAIN'",
                Integer.class, productId);
        assertEquals(stockBefore - 2, stockAfter, "主库存应扣减2");

        // 7) 幂等：同一单号重复消费不再重复扣（fulfill 直接调一次）
        seckill.fulfill(orderNo, actId, "tester", "199", productId, 1);
        int stockFinal = jdbc.queryForObject(
                "SELECT qty FROM stock WHERE product_id=? AND warehouse='MAIN'",
                Integer.class, productId);
        assertEquals(stockBefore - 2, stockFinal, "重复消息幂等，不再扣库存");
    }
}
