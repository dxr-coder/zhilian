package com.jxc.control;

import com.jxc.JxcApplication;
import com.jxc.api.HotController;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.auth.UserSession;
import com.jxc.hot.HotService;
import com.jxc.purchase.PurchaseService;
import com.jxc.sale.SaleService;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.ActiveProfiles;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

/**
 * 功能：黑马移植③销量热度榜（ZSet）——出库 ZINCRBY 上榜，TopN 降序
 * 前置：Redis 在线；出库走真实状态机触发 onSale 钩子。
 */
@SpringBootTest(classes = JxcApplication.class)
@ActiveProfiles("test")
class HotTest {

    @Autowired
    private SaleService sale;

    @Autowired
    private HotService hot;

    @Autowired
    private HotController controller;

    @BeforeEach
    void login() {
        AuthContext.set(new UserSession("tester", Role.OPERATOR));
    }

    @AfterEach
    void logout() {
        AuthContext.clear();
    }

    @Test
    void shipIncreasesHotScore_andTopSorted() {
        Long pid = 1L; // SKU-001
        double before = scoreOf(pid);

        // 真实出库 3 件 → 热度 +3
        Map<String, Object> c = sale.create("热度测试客户",
                List.of(new PurchaseService.ItemReq(pid, 3, new BigDecimal("10"))), "tester");
        String no = (String) c.get("orderNo");
        sale.transition(no, "APPROVED", "tester");
        sale.transition(no, "SHIPPED", "tester");

        double after = scoreOf(pid);
        assertEquals(3.0, after - before, 0.01, "出库3件热度应+3");

        // 榜单接口：降序返回且含该商品
        List<Map<String, Object>> top = controller.top(10).data();
        assertFalse(top.isEmpty(), "热度榜不应为空");
        assertTrue(top.stream().anyMatch(r -> pid.equals(((Number) r.get("id")).longValue())
                || pid.equals(r.get("product_id")) || pid.equals(r.get("id"))),
                "出库商品应在榜上");
        for (int i = 1; i < top.size(); i++) {
            long prev = ((Number) top.get(i - 1).get("hot_score")).longValue();
            long cur = ((Number) top.get(i).get("hot_score")).longValue();
            assertTrue(prev >= cur, "热度榜必须按分数降序");
        }

        // 直接 API 也可用
        hot.onSale(pid, 5);
        assertEquals(after + 5, scoreOf(pid), 0.01);
    }

    private double scoreOf(long productId) {
        Double s = scoreViaHot(productId);
        return s == null ? 0 : s;
    }

    @Autowired
    private org.springframework.data.redis.core.StringRedisTemplate redis;

    private Double scoreViaHot(long productId) {
        return redis.opsForZSet().score("hot:products", String.valueOf(productId));
    }
}
