package com.jxc.api;

import com.jxc.JxcApplication;
import com.jxc.common.BizException;
import com.jxc.purchase.PurchaseService;
import com.jxc.sale.SaleService;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.ActiveProfiles;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

/**
 * 功能：状态机非法迁移 409 + 金额阈值审批门禁。
 * 数据流向：transition(COMPLETED→X) 期望 conflict；大额采购未审批 ORDERED 期望 conflict。
 */
@SpringBootTest(classes = JxcApplication.class)
@ActiveProfiles("test")
class StateMachineAndAuthTest {

    @Autowired
    private SaleService sale;

    @Autowired
    private PurchaseService purchase;

    @Test
    void illegalSaleTransition_conflict409() {
        Map<String, Object> created = sale.create("测试客户",
                List.of(new PurchaseService.ItemReq(1L, 1, new BigDecimal("10"))), "tester");
        String no = (String) created.get("orderNo");
        // DRAFT 不能直接 SHIPPED
        BizException ex = assertThrows(BizException.class,
                () -> sale.transition(no, "SHIPPED", "tester"));
        assertEquals(409, ex.getCode());
        assertTrue(ex.getMessage().contains("不允许") || ex.getMessage().contains("非法迁移"));

        // 推到终态后再非法
        sale.transition(no, "APPROVED", "tester");
        sale.transition(no, "SHIPPED", "tester");
        sale.transition(no, "COMPLETED", "tester");
        BizException ex2 = assertThrows(BizException.class,
                () -> sale.transition(no, "DRAFT", "tester"));
        assertEquals(409, ex2.getCode());
    }

    @Test
    void illegalPurchaseTransition_conflict409() {
        Map<String, Object> created = purchase.create("测试供应商",
                List.of(new PurchaseService.ItemReq(1L, 1, new BigDecimal("5"))), "tester");
        String no = (String) created.get("orderNo");
        BizException ex = assertThrows(BizException.class,
                () -> purchase.transition(no, "RECEIVED", "tester")); // DRAFT 不能跳 RECEIVED
        assertEquals(409, ex.getCode());
    }

    @Test
    void largePurchase_withoutApproval_blocked() {
        // 金额 18000 > 阈值 5000 → ORDERED 必须先审批
        Map<String, Object> created = purchase.create("大额供应商",
                List.of(new PurchaseService.ItemReq(1L, 100, new BigDecimal("180"))), "tester");
        String no = (String) created.get("orderNo");
        assertEquals(Boolean.TRUE, created.get("needApproval"));

        BizException ex = assertThrows(BizException.class,
                () -> purchase.transition(no, "ORDERED", "tester"));
        assertEquals(409, ex.getCode());
        assertTrue(ex.getMessage().contains("审批"), ex.getMessage());
    }

    @Test
    void smallPurchase_underThreshold_passes() {
        // 金额 200 < 5000 → 直接 ORDERED
        Map<String, Object> created = purchase.create("小额供应商",
                List.of(new PurchaseService.ItemReq(1L, 1, new BigDecimal("200"))), "tester");
        String no = (String) created.get("orderNo");
        assertEquals(Boolean.FALSE, created.get("needApproval"));
        Map<String, Object> r = purchase.transition(no, "ORDERED", "tester");
        assertEquals("ORDERED", r.get("to"));
    }
}
