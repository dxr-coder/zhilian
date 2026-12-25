package com.jxc.biz;

import com.jxc.JxcApplication;
import com.jxc.api.DeliveryController;
import com.jxc.api.ExportController;
import com.jxc.api.OpsController;
import com.jxc.api.PromoController;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.auth.UserSession;
import com.jxc.common.BizException;
import com.jxc.purchase.PurchaseService;
import com.jxc.sale.SaleService;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;

import java.math.BigDecimal;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

/**
 * 功能：批次③ 报价促销 / 配送状态机 / 目标待办ABC / CSV 交换。
 */
@SpringBootTest(classes = JxcApplication.class)
@ActiveProfiles("test")
class BizPlusTest {

    @Autowired
    private PromoController promo;

    @Autowired
    private DeliveryController delivery;

    @Autowired
    private OpsController ops;

    @Autowired
    private ExportController exportCtl;

    @Autowired
    private SaleService sale;

    @Autowired
    private JdbcTemplate jdbc;

    @BeforeEach
    void login() {
        AuthContext.set(new UserSession("tester", Role.OPERATOR));
    }

    @AfterEach
    void logout() {
        AuthContext.clear();
    }

    @Test
    void quote_goldQty20_hitsReduceAndGift() {
        // GOLD 起批 10：单价 255 × 20 = 5100 ≥ 5000 → 满减300；≥299 → 赠品
        Map<String, Object> q = promo.quote("SKU-001", "GOLD", 20).data();
        assertEquals(0, new BigDecimal("255.00")
                .compareTo((BigDecimal) q.get("unit_price")), "GOLD 单价应为等级价 255");
        assertEquals(0, new BigDecimal("5100.00")
                .compareTo((BigDecimal) q.get("gross")));
        assertEquals(0, new BigDecimal("300.00")
                .compareTo((BigDecimal) q.get("discount_total")), "应命中满减 300");
        assertEquals(0, new BigDecimal("4800.00")
                .compareTo((BigDecimal) q.get("final_amt")));

        // 普通客户 qty=1：NORMAL 等级价 285（起批1）；285 < 299 赠品线、< 5000 满减线 → 无优惠
        Map<String, Object> q2 = promo.quote("SKU-001", "NORMAL", 1).data();
        assertEquals(0, new BigDecimal("285.00")
                .compareTo((BigDecimal) q2.get("unit_price")));
        assertEquals(0, BigDecimal.ZERO
                .compareTo((BigDecimal) q2.get("discount_total")), "不满门槛无优惠");
    }

    @Test
    void delivery_autoCreatedOnShip_andStateMachine() {
        Map<String, Object> c = sale.create("配送测试客户",
                List.of(new PurchaseService.ItemReq(1L, 1, new BigDecimal("50"))), "tester");
        String no = (String) c.get("orderNo");
        sale.transition(no, "APPROVED", "tester");
        sale.transition(no, "SHIPPED", "tester");
        try {
            // 出库自动建配送单
            List<Map<String, Object>> rows = jdbc.queryForList(
                    "SELECT delivery_no, status FROM delivery WHERE sale_order_no=?", no);
            assertFalse(rows.isEmpty(), "出库必须自动建配送单");
            String dlNo = String.valueOf(rows.get(0).get("delivery_no"));
            assertEquals("PICKED", rows.get(0).get("status"));

            // 状态机：PICKED → IN_TRANSIT → SIGNED；终态非法 409
            assertEquals("IN_TRANSIT", delivery.transition(dlNo, Map.of("to", "IN_TRANSIT"))
                    .data().get("to"));
            assertEquals("SIGNED", delivery.transition(dlNo, Map.of("to", "SIGNED"))
                    .data().get("to"));
            BizException ex = assertThrows(BizException.class,
                    () -> delivery.transition(dlNo, Map.of("to", "IN_TRANSIT")));
            assertEquals(409, ex.getCode());

            // 在途搜索
            Map<String, Object> found = delivery.search(no).data();
            assertEquals(1, ((Number) found.get("count")).intValue());
        } finally {
            jdbc.update("DELETE FROM delivery WHERE sale_order_no=?", no);
        }
    }

    @Test
    void targetTodoAbc() {
        // 目标 set/get
        String period = LocalDate.now().format(DateTimeFormatter.ofPattern("yyyy-MM"));
        ops.setTarget(Map.of("period", period, "target_amt", 12345));
        Map<String, Object> t = ops.target().data();
        assertEquals(period, t.get("period"));
        assertEquals(0, new BigDecimal("12345")
                .compareTo(new BigDecimal(String.valueOf(t.get("target")))));

        // 待办 6 类聚合
        List<Map<String, Object>> todo = ops.todo().data();
        assertEquals(6, todo.size());
        assertTrue(todo.stream().anyMatch(i -> "OVERDUE".equals(i.get("type"))));

        // ABC：类别只允许 A/B/C，累计占比单调不减
        List<Map<String, Object>> abc = ops.abc().data();
        BigDecimal prevCum = BigDecimal.ZERO;
        for (Map<String, Object> r : abc) {
            String cls = String.valueOf(r.get("abc"));
            assertTrue(cls.equals("A") || cls.equals("B") || cls.equals("C"));
            BigDecimal cum = new BigDecimal(String.valueOf(r.get("cum_share")));
            assertTrue(cum.compareTo(prevCum) >= 0, "累计占比必须单调不减");
            prevCum = cum;
        }

        // 呆滞：列表结构存在（演示库新种子不一定 90 天，只要接口不炸）
        assertNotNull(ops.slowMoving().data());
    }

    @Test
    void csvExportImport_roundtrip() {
        String sku = "SKU-CSV-" + (System.nanoTime() % 100000);
        String csv = "sku,name,category,unit_price,cost_price,safety_qty\n"
                + sku + ",CSV测试品,测试,10,6,5\n";
        try {
            Map<String, Object> r = exportCtl.importProducts(new ExportController.ImportReq(csv)).data();
            assertEquals(1, ((Number) r.get("inserted")).intValue());

            // 幂等：重复导入跳过
            Map<String, Object> r2 = exportCtl.importProducts(new ExportController.ImportReq(csv)).data();
            assertEquals(0, ((Number) r2.get("inserted")).intValue());
            assertEquals(1, ((Number) r2.get("skipped")).intValue());

            // 导出包含该 sku
            String body = exportCtl.exportProducts().getBody();
            assertNotNull(body);
            assertTrue(body.contains(sku));
        } finally {
            jdbc.update("DELETE FROM stock WHERE product_id IN "
                    + "(SELECT id FROM product WHERE sku=?)", sku);
            jdbc.update("DELETE FROM product WHERE sku=?", sku);
        }
    }
}
