package com.jxc.control;

import com.jxc.JxcApplication;
import com.jxc.api.StocktakeController;
import com.jxc.api.WarrantyController;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.auth.UserSession;
import com.jxc.common.BizException;
import com.jxc.sale.SaleService;
import com.jxc.purchase.PurchaseService;
import com.jxc.stock.StockService;
import com.jxc.store.StoreScope;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

/**
 * 功能：批次② 保修工单状态机 / 盘点差异调账 / 门店行级权限。
 * 数据流向：Controller 直调 → 断言状态机 409、盘点调账流水、门店过滤。
 */
@SpringBootTest(classes = JxcApplication.class)
@ActiveProfiles("test")
class QualityAndScopeTest {

    @Autowired
    private WarrantyController warranty;

    @Autowired
    private StocktakeController stocktake;

    @Autowired
    private SaleService sale;

    @Autowired
    private StockService stock;

    @Autowired
    private StoreScope storeScope;

    @Autowired
    private JdbcTemplate jdbc;

    private String serial;

    @BeforeEach
    void login() {
        AuthContext.set(new UserSession("tester", Role.OPERATOR));
        serial = "SN-T-" + System.nanoTime();
        Long pid = jdbc.queryForObject("SELECT id FROM product WHERE sku='SKU-001'", Long.class);
        jdbc.update("INSERT INTO stock_serial(serial_no, product_id, warehouse, status) "
                + "VALUES (?,?, 'MAIN', 'IN_STOCK')", serial, pid);
    }

    @AfterEach
    void cleanup() {
        AuthContext.clear();
        jdbc.update("DELETE FROM warranty_ticket WHERE serial_no=?", serial);
        jdbc.update("DELETE FROM stock_serial WHERE serial_no=?", serial);
    }

    @Test
    void warrantyStateMachine_andInWarrantyCheck() {
        // 建单
        Map<String, Object> created = warranty.create(Map.of(
                "serial_no", serial,
                "customer", "保修测试客户",
                "purchase_date", "2026-11-01",
                "issue", "不通电"
        )).data();
        String no = (String) created.get("ticket_no");
        assertEquals("OPEN", created.get("status"));

        // 合法迁移链
        assertEquals("PROCESSING", warranty.transition(no, Map.of("to", "PROCESSING")).data().get("to"));
        assertEquals("RESOLVED", warranty.transition(no, Map.of("to", "RESOLVED")).data().get("to"));
        assertEquals("CLOSED", warranty.transition(no, Map.of("to", "CLOSED")).data().get("to"));

        // 终态非法迁移 → 409
        BizException ex = assertThrows(BizException.class,
                () -> warranty.transition(no, Map.of("to", "PROCESSING")));
        assertEquals(409, ex.getCode());
        assertTrue(ex.getMessage().contains("非法迁移"));

        // 在保判断：2026-11-01 购买 + 12 个月 → 在保
        Map<String, Object> chk = warranty.check(serial).data();
        assertEquals(Boolean.TRUE, chk.get("in_warranty"));
        assertTrue(String.valueOf(chk.get("expire_date")).contains("2027"));
    }

    @Test
    void stocktake_diffAdjustsStock_withFlow() {
        // 建测试品：账面 10
        jdbc.update("DELETE FROM stock_flow WHERE product_id IN "
                + "(SELECT id FROM product WHERE sku='SKU-STK')");
        jdbc.update("DELETE FROM stock WHERE product_id IN "
                + "(SELECT id FROM product WHERE sku='SKU-STK')");
        jdbc.update("DELETE FROM product WHERE sku='SKU-STK'");
        jdbc.update("INSERT INTO product(sku, name, category, unit_price, cost_price, safety_qty) "
                + "VALUES ('SKU-STK','盘点测试品','测试',5,3,0)");
        Long pid = jdbc.queryForObject("SELECT id FROM product WHERE sku='SKU-STK'", Long.class);
        jdbc.update("INSERT INTO stock(product_id, warehouse, qty) VALUES (?, 'MAIN', 10)", pid);

        try {
            String no = (String) stocktake.create(Map.of("warehouse", "MAIN"))
                    .data().get("stocktake_no");
            Map<String, Object> detail = stocktake.get(no).data();
            @SuppressWarnings("unchecked")
            List<Map<String, Object>> items = (List<Map<String, Object>>) detail.get("items");
            assertFalse(items.isEmpty(), "快照行必须非空");

            // 所有行：默认实盘=账面；SKU-STK 实盘 8（差 -2）
            for (Map<String, Object> it : items) {
                long ipid = ((Number) it.get("product_id")).longValue();
                int sysq = ((Number) it.get("system_qty")).intValue();
                int actual = (ipid == pid) ? 8 : sysq;
                stocktake.setItem(no, Map.of("product_id", ipid, "actual_qty", actual));
            }

            // 未录完不能确认 → 400（这里已录完，改测状态机：先确认成功）
            Map<String, Object> confirmed = stocktake.confirm(no).data();
            assertEquals("CONFIRMED", confirmed.get("status"));
            assertEquals(1, ((Number) confirmed.get("adjusted_lines")).intValue());

            // 库存 10 → 8，且有 ADJUST 流水
            Map<String, Object> st = stock.get(pid, "MAIN");
            assertEquals(8, ((Number) st.get("qty")).intValue());
            Integer flows = jdbc.queryForObject(
                    "SELECT COUNT(*) FROM stock_flow WHERE ref_type='CHECK' AND ref_id=? "
                            + "AND direction='ADJUST'", Integer.class, no);
            assertEquals(1, flows);

            // 已确认再改 → 409
            BizException ex = assertThrows(BizException.class,
                    () -> stocktake.setItem(no, Map.of("product_id", pid, "actual_qty", 9)));
            assertEquals(409, ex.getCode());
        } finally {
            jdbc.update("DELETE FROM stocktake_item WHERE stocktake_id IN "
                    + "(SELECT id FROM stocktake WHERE stocktake_no LIKE 'ST-%')");
            jdbc.update("DELETE FROM stocktake WHERE stocktake_no LIKE 'ST-%'");
            jdbc.update("DELETE FROM stock_flow WHERE product_id=?", pid);
            jdbc.update("DELETE FROM stock WHERE product_id=?", pid);
            jdbc.update("DELETE FROM product WHERE sku='SKU-STK'");
        }
    }

    @Test
    void storeScope_rowLevelFilter() {
        Long storeId = jdbc.queryForObject(
                "SELECT id FROM store WHERE code='SN-HD'", Long.class);
        try {
            // 给 operator 绑定门店
            jdbc.update("UPDATE sys_user SET store_id=? WHERE username='operator'", storeId);
            AuthContext.set(new UserSession("operator", Role.OPERATOR));

            // 开单自动挂本店
            Map<String, Object> c = sale.create("门店测试客户",
                    List.of(new PurchaseService.ItemReq(1L, 1, new BigDecimal("10"))), "operator");
            String no = (String) c.get("orderNo");
            Long sid = jdbc.queryForObject(
                    "SELECT store_id FROM sale_order WHERE order_no=?", Long.class, no);
            assertEquals(storeId, sid, "门店用户开单必须挂本店");

            // 行级过滤：带范围只看到本店单
            List<Map<String, Object>> scoped = sale.list(storeId);
            assertTrue(scoped.stream().anyMatch(r -> no.equals(r.get("order_no"))));
            List<Map<String, Object>> other = sale.list(storeId + 999);
            assertTrue(other.stream().noneMatch(r -> no.equals(r.get("order_no"))),
                    "别的门店范围绝不能看到本店单");

            // ADMIN 语义（StoreScope 对 ADMIN 返回 null → 全量）
            AuthContext.set(new UserSession("admin", Role.ADMIN));
            assertNull(storeScope.currentStoreId());
        } finally {
            jdbc.update("UPDATE sys_user SET store_id=NULL WHERE username='operator'");
            jdbc.update("DELETE FROM sale_order_item WHERE order_id IN "
                    + "(SELECT id FROM sale_order WHERE customer='门店测试客户')");
            jdbc.update("DELETE FROM sale_order WHERE customer='门店测试客户'");
        }
    }
}
