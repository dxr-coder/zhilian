package com.jxc.finance;

import com.jxc.JxcApplication;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.auth.UserSession;
import com.jxc.common.BizException;
import com.jxc.purchase.PurchaseService;
import com.jxc.sale.SaleService;
import com.jxc.stock.StockService;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.ActiveProfiles;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

/**
 * 功能：财务闭环——出库挂应收、收款核销、超额收款 409。
 * 数据流向：sale SHIPPED → receivable；pay 部分/全额；超额 → conflict。
 */
@SpringBootTest(classes = JxcApplication.class)
@ActiveProfiles("test")
class FinanceFlowTest {

    @Autowired
    private SaleService sale;

    @Autowired
    private FinanceService finance;

    @Autowired
    private StockService stock;

    @AfterEach
    void clearCtx() {
        AuthContext.clear();
    }

    @Test
    void shipCreatesReceivable_andPayWorks() {
        var st0 = stock.get(1L, "MAIN");
        int have = ((Number) st0.get("qty")).intValue();
        if (have < 5) {
            stock.receive(1L, "MAIN", 20 - have, "TEST", "seed");
        }
        AuthContext.set(new UserSession("operator", Role.OPERATOR));
        Map<String, Object> c = sale.create("财务测试客户",
                List.of(new PurchaseService.ItemReq(1L, 2, new BigDecimal("100.00"))), "operator");
        String no = (String) c.get("orderNo");
        sale.transition(no, "APPROVED", "operator");
        sale.transition(no, "SHIPPED", "operator");

        List<Map<String, Object>> list = finance.listReceivable(null);
        assertTrue(list.stream().anyMatch(r -> no.equals(r.get("sale_order_no"))),
                "出库后必须有应收");

        // 部分收款
        Map<String, Object> p1 = finance.pay(no, new BigDecimal("50.00"), "TRANSFER");
        assertEquals("PARTIAL", p1.get("status"));

        // 超额 → 409
        BizException ex = assertThrows(BizException.class,
                () -> finance.pay(no, new BigDecimal("9999.00"), "TRANSFER"));
        assertEquals(409, ex.getCode());

        // 收完
        Map<String, Object> p2 = finance.pay(no, new BigDecimal("150.00"), "CASH");
        assertEquals("PAID", p2.get("status"));

        Map<String, Object> sum = finance.summary();
        assertNotNull(sum.get("recovery_rate"));
        assertNotNull(sum.get("total_receivable"));
    }
}
