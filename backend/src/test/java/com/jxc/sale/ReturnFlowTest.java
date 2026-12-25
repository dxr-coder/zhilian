package com.jxc.sale;

import com.jxc.JxcApplication;
import com.jxc.common.BizException;
import com.jxc.purchase.PurchaseService;
import com.jxc.stock.StockService;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.jdbc.core.JdbcTemplate;

import java.util.List;

import static org.junit.jupiter.api.Assertions.*;

/**
 * 功能：销售退货——出库后 RETURNED，库存加回；草稿不可退。
 */
@SpringBootTest(classes = JxcApplication.class)
@ActiveProfiles("test")
class ReturnFlowTest {

    @Autowired
    private SaleService sale;

    @Autowired
    private StockService stock;

    @Autowired
    private JdbcTemplate jdbc;

    @Test
    void returnRestoresStock() {
        Long pid = 1L;
        // 保证有足够库存（其它测试可能扣过）
        var st0 = stock.get(pid, "MAIN");
        int have = ((Number) st0.get("qty")).intValue();
        if (have < 10) {
            stock.receive(pid, "MAIN", 20 - have, "TEST", "seed");
        }
        int before = ((Number) stock.get(pid, "MAIN").get("qty")).intValue();

        var order = sale.create("退货测试客户",
                List.of(new PurchaseService.ItemReq(pid, 2, java.math.BigDecimal.valueOf(299))),
                "tester");
        String no = (String) order.get("orderNo");
        sale.transition(no, "APPROVED", "tester");
        sale.transition(no, "SHIPPED", "tester");
        int mid = ((Number) stock.get(pid, "MAIN").get("qty")).intValue();
        assertEquals(before - 2, mid, "出库应扣2");

        sale.transition(no, "COMPLETED", "tester");
        sale.transition(no, "RETURNED", "tester");
        int after = ((Number) stock.get(pid, "MAIN").get("qty")).intValue();
        assertEquals(before, after, "退货应加回2");

        String st = jdbc.queryForObject(
                "SELECT status FROM sale_order WHERE order_no=?", String.class, no);
        assertEquals("RETURNED", st);
    }

    @Test
    void illegalReturnFromDraftFails() {
        var order = sale.create("非法退货",
                List.of(new PurchaseService.ItemReq(1L, 1, java.math.BigDecimal.TEN)),
                "tester");
        String no = (String) order.get("orderNo");
        assertThrows(BizException.class,
                () -> sale.transition(no, "RETURNED", "tester"));
    }
}
