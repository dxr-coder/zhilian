package com.jxc.supply;

import com.jxc.JxcApplication;
import com.jxc.api.CreditController;
import com.jxc.api.PayableController;
import com.jxc.api.SupplierController;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.auth.UserSession;
import com.jxc.common.BizException;
import com.jxc.finance.FinanceService;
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
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

/**
 * 功能：批次① 供应商合同 / 应付付款 / 信用催收 测试。
 * 数据流向：Controller/Service 直调 → 断言形状与状态迁移；409 覆盖超额付款与超信用额度。
 */
@SpringBootTest(classes = JxcApplication.class)
@ActiveProfiles("test")
class VendorPayableTest {

    @Autowired
    private SupplierController supplier;

    @Autowired
    private PayableController payable;

    @Autowired
    private CreditController credit;

    @Autowired
    private FinanceService finance;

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
    void supplierSearchContractsQuotes() {
        // 全量：种子供应商在
        List<Map<String, Object>> all = supplier.list(null).data();
        assertTrue(all.stream().anyMatch(s -> "SUP-MIDEA".equals(s.get("code"))));

        // 关键字搜索
        List<Map<String, Object>> hit = supplier.list("美的").data();
        assertFalse(hit.isEmpty());
        assertTrue(String.valueOf(hit.get(0).get("name")).contains("美的"));

        // 合同条款按关键词搜（违约金条款在 CT-2026-001）
        List<Map<String, Object>> ct = supplier.contracts("违约").data();
        assertFalse(ct.isEmpty());
        assertTrue(String.valueOf(ct.get(0).get("terms")).contains("违约金"));

        // 比价：SKU-001 三家报价，价格升序
        List<Map<String, Object>> quotes = supplier.quotes("SKU-001").data();
        assertTrue(quotes.size() >= 3, "quotes=" + quotes.size());
        for (int i = 1; i < quotes.size(); i++) {
            BigDecimal prev = new BigDecimal(String.valueOf(quotes.get(i - 1).get("price")));
            BigDecimal cur = new BigDecimal(String.valueOf(quotes.get(i).get("price")));
            assertTrue(prev.compareTo(cur) <= 0, "报价必须升序");
        }
    }

    @Test
    void payablePayFlow_partialThenPaid_thenConflict() {
        String no = "PO-TEST-" + System.nanoTime();
        jdbc.update("INSERT INTO payable(purchase_order_no, supplier, total_amt, paid_amt, status, due_date) "
                + "VALUES (?,?,?,0,'OPEN', DATE_ADD(CURDATE(), INTERVAL 10 DAY))",
                no, "测试供应商", new BigDecimal("1000"));
        Long id = jdbc.queryForObject(
                "SELECT id FROM payable WHERE purchase_order_no=?", Long.class, no);

        try {
            // 部分付款 → PARTIAL
            Map<String, Object> r1 = payable.pay(id, Map.of("amount", 400)).data();
            assertEquals("PARTIAL", r1.get("status"));
            // 付清 → PAID
            Map<String, Object> r2 = payable.pay(id, Map.of("amount", 600)).data();
            assertEquals("PAID", r2.get("status"));
            // 再付 → 409
            BizException ex = assertThrows(BizException.class,
                    () -> payable.pay(id, Map.of("amount", 1)));
            assertEquals(409, ex.getCode());
        } finally {
            jdbc.update("DELETE FROM payable_payment WHERE payable_id=?", id);
            jdbc.update("DELETE FROM payable WHERE id=?", id);
        }
    }

    @Test
    void overdueList_includesPastDueReceivable() {
        String no = "SO-OVD-" + System.nanoTime();
        jdbc.update("INSERT INTO receivable(sale_order_no, customer, total_amt, paid_amt, status, due_date) "
                + "VALUES (?,?,?,0,'OPEN', DATE_SUB(CURDATE(), INTERVAL 5 DAY))",
                no, "逾期测试客户", new BigDecimal("8888"));
        try {
            List<Map<String, Object>> rows = credit.overdue().data();
            Map<String, Object> hit = rows.stream()
                    .filter(r -> no.equals(r.get("sale_order_no"))).findFirst().orElse(null);
            assertNotNull(hit, "逾期单必须出现在催收清单");
            assertEquals(5, ((Number) hit.get("days_overdue")).intValue());
            assertEquals(0, new BigDecimal("8888")
                    .compareTo(new BigDecimal(String.valueOf(hit.get("left_amt")))));
        } finally {
            jdbc.update("DELETE FROM receivable WHERE sale_order_no=?", no);
        }
    }

    @Test
    void creditLimit_overShipBlocked409() {
        String customer = "信用额度测试客户";
        // 授信 10 元、账期 1 天
        credit.upsert(Map.of("customer", customer, "credit_limit", 10, "payment_days", 1));
        try {
            // 第一单 8 元 ≤ 10 → 挂账成功
            Map<String, Object> s1 = sale.create(customer,
                    List.of(new PurchaseService.ItemReq(1L, 1, new BigDecimal("8"))), "tester");
            String no1 = (String) s1.get("orderNo");
            sale.transition(no1, "APPROVED", "tester");
            sale.transition(no1, "SHIPPED", "tester");
            assertEquals(1, jdbc.queryForObject(
                    "SELECT COUNT(*) FROM receivable WHERE sale_order_no=?", Integer.class, no1));

            // 第二单 8 元 → 已占用 8 + 8 > 10 → 409
            Map<String, Object> s2 = sale.create(customer,
                    List.of(new PurchaseService.ItemReq(1L, 1, new BigDecimal("8"))), "tester");
            String no2 = (String) s2.get("orderNo");
            sale.transition(no2, "APPROVED", "tester");
            BizException ex = assertThrows(BizException.class,
                    () -> sale.transition(no2, "SHIPPED", "tester"));
            assertEquals(409, ex.getCode());
            assertTrue(ex.getMessage().contains("信用额度"));
        } finally {
            // 清理该客户的应收/支付/销售单/授信
            List<Long> arIds = jdbc.queryForList(
                    "SELECT id FROM receivable WHERE customer=?", Long.class, customer);
            for (Long arId : arIds) {
                jdbc.update("DELETE FROM payment WHERE receivable_id=?", arId);
            }
            jdbc.update("DELETE FROM receivable WHERE customer=?", customer);
            jdbc.update("DELETE FROM sale_order_item WHERE order_id IN "
                    + "(SELECT id FROM sale_order WHERE customer=?)", customer);
            jdbc.update("DELETE FROM sale_order WHERE customer=?", customer);
            jdbc.update("DELETE FROM customer_credit WHERE customer=?", customer);
        }
    }

    @Test
    void receivableDueDate_setFromCreditTerms() {
        String customer = "账期测试客户";
        credit.upsert(Map.of("customer", customer, "credit_limit", 100000, "payment_days", 45));
        try {
            Map<String, Object> s = sale.create(customer,
                    List.of(new PurchaseService.ItemReq(1L, 1, new BigDecimal("50"))), "tester");
            String no = (String) s.get("orderNo");
            sale.transition(no, "APPROVED", "tester");
            sale.transition(no, "SHIPPED", "tester");
            Integer days = jdbc.queryForObject(
                    "SELECT DATEDIFF(due_date, CURDATE()) FROM receivable WHERE sale_order_no=?",
                    Integer.class, no);
            assertNotNull(days);
            assertEquals(45, days.intValue(), "到期日 = 挂账日 + 客户账期 45 天");
        } finally {
            List<Long> arIds = jdbc.queryForList(
                    "SELECT id FROM receivable WHERE customer=?", Long.class, customer);
            for (Long arId : arIds) {
                jdbc.update("DELETE FROM payment WHERE receivable_id=?", arId);
            }
            jdbc.update("DELETE FROM receivable WHERE customer=?", customer);
            jdbc.update("DELETE FROM sale_order_item WHERE order_id IN "
                    + "(SELECT id FROM sale_order WHERE customer=?)", customer);
            jdbc.update("DELETE FROM sale_order WHERE customer=?", customer);
            jdbc.update("DELETE FROM customer_credit WHERE customer=?", customer);
        }
    }
}
