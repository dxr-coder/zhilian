package com.jxc.biz;

import com.jxc.JxcApplication;
import com.jxc.api.ExportController;
import com.jxc.api.OpsController;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.auth.UserSession;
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
 * 功能：满血化收尾——赠品真联动 / 满减真抵扣 / 提成引擎 / Excel 导入导出。
 * 数据流向：sale SHIPPED → promo 生效（赠品扣库存+0元行、满减写 discount 并按折后挂应收）
 *          GET /api/commission → 阶梯匹配；XLSX 导出字节 / 导入 rows 幂等。
 */
@SpringBootTest(classes = JxcApplication.class)
@ActiveProfiles("test")
class FullBloodTest {

    @Autowired
    private SaleService sale;

    @Autowired
    private OpsController ops;

    @Autowired
    private ExportController exportCtl;

    @Autowired
    private JdbcTemplate jdbc;

    private String customer;

    @BeforeEach
    void login() {
        AuthContext.set(new UserSession("tester", Role.OPERATOR));
        customer = "满血测试客户-" + System.nanoTime() % 100000;
    }

    @AfterEach
    void cleanup() {
        AuthContext.clear();
        List<Long> arIds = jdbc.queryForList(
                "SELECT id FROM receivable WHERE customer=?", Long.class, customer);
        for (Long id : arIds) {
            jdbc.update("DELETE FROM payment WHERE receivable_id=?", id);
        }
        jdbc.update("DELETE FROM receivable WHERE customer=?", customer);
        jdbc.update("DELETE FROM delivery WHERE sale_order_no IN "
                + "(SELECT order_no FROM sale_order WHERE customer=?)", customer);
        jdbc.update("DELETE FROM sale_order_item WHERE order_id IN "
                + "(SELECT id FROM sale_order WHERE customer=?)", customer);
        jdbc.update("DELETE FROM sale_order WHERE customer=?", customer);
        // 恢复赠品库存基准（赠品测试会扣 1）
        jdbc.update("UPDATE stock SET qty=50, version=version+1 WHERE product_id="
                + "(SELECT id FROM product WHERE sku='SKU-GIFT') AND warehouse='MAIN'");
        // 清理 Excel 测试品
        jdbc.update("DELETE FROM product WHERE sku IN ('SKU-XLSX')");
    }

    @Test
    void giftPromo_deductsGiftStock_andZeroPriceLine() {
        Long giftPid = jdbc.queryForObject(
                "SELECT id FROM product WHERE sku='SKU-GIFT'", Long.class);
        int giftBefore = qtyOf(giftPid);

        // 300 元单 ≥ 赠品门槛 299 → 赠品出库
        Map<String, Object> c = sale.create(customer,
                List.of(new PurchaseService.ItemReq(1L, 1, new BigDecimal("300"))), "tester");
        String no = (String) c.get("orderNo");
        sale.transition(no, "APPROVED", "tester");
        sale.transition(no, "SHIPPED", "tester");

        assertEquals(giftBefore - 1, qtyOf(giftPid), "赠品库存必须真扣 1");
        Integer giftLines = jdbc.queryForObject(
                "SELECT COUNT(*) FROM sale_order_item i JOIN sale_order o ON o.id=i.order_id "
                        + "WHERE o.order_no=? AND i.product_id=? AND i.price=0",
                Integer.class, no, giftPid);
        assertEquals(1, giftLines, "必须有 0 元赠品明细行");
        Integer giftFlows = jdbc.queryForObject(
                "SELECT COUNT(*) FROM stock_flow WHERE ref_type='SALE_GIFT' AND ref_id=?",
                Integer.class, no);
        assertEquals(1, giftFlows, "赠品扣减必须有 SALE_GIFT 流水");
    }

    @Test
    void reducePromo_discountsReceivable() {
        // 5100 元单 ≥ 满减门槛 5000 → 折扣 300，应收按 4800 挂
        Map<String, Object> c = sale.create(customer,
                List.of(new PurchaseService.ItemReq(1L, 1, new BigDecimal("5100"))), "tester");
        String no = (String) c.get("orderNo");
        sale.transition(no, "APPROVED", "tester");
        sale.transition(no, "SHIPPED", "tester");

        BigDecimal discount = jdbc.queryForObject(
                "SELECT discount FROM sale_order WHERE order_no=?", BigDecimal.class, no);
        assertEquals(0, new BigDecimal("300").compareTo(discount), "满减 300 必须落 discount 列");

        BigDecimal arTotal = jdbc.queryForObject(
                "SELECT total_amt FROM receivable WHERE sale_order_no=?", BigDecimal.class, no);
        assertEquals(0, new BigDecimal("4800").compareTo(arTotal), "应收必须按折后 4800 挂账");
    }

    @Test
    void commissionEngine_matchesTierAndComputes() {
        Map<String, Object> cm = ops.commission().data();
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> tiers = (List<Map<String, Object>>) cm.get("tiers");
        assertTrue(tiers.size() >= 3, "三档阶梯必须在");
        BigDecimal actual = (BigDecimal) cm.get("actual");
        BigDecimal rate = (BigDecimal) cm.get("matched_rate");
        BigDecimal commission = (BigDecimal) cm.get("commission");
        // 公式自洽：commission = actual × matched_rate（±0.01 容差）
        BigDecimal expect = actual.multiply(rate).setScale(2, java.math.RoundingMode.HALF_UP);
        assertEquals(0, expect.compareTo(commission), "提成必须 = 实绩 × 匹配档比例");
        // 达成率 ≥ 0 必匹配到至少基本盘
        assertTrue(rate.signum() > 0, "至少匹配到基本盘 0.5%");
    }

    @Test
    void xlsx_exportBytes_and_importIdempotent() throws Exception {
        // 导出：非空 xlsx 字节
        byte[] xlsx = exportCtl.exportProductsXlsx().getBody();
        assertNotNull(xlsx);
        assertTrue(xlsx.length > 500, "xlsx 必须有内容");
        assertEquals((byte) 'P', xlsx[0]); // PK zip 头（xlsx 是 zip）

        // 导入：首次新增，重导跳过
        List<List<String>> rows = List.of(
                List.of("sku", "name", "category", "unit_price", "cost_price", "safety_qty"),
                List.of("SKU-XLSX", "Excel导入品", "测试", "10", "5", "3"));
        Map<String, Object> r1 = exportCtl.importProductsXlsx(
                new ExportController.XlsxImportReq(rows)).data();
        assertEquals(1, ((Number) r1.get("inserted")).intValue());
        Map<String, Object> r2 = exportCtl.importProductsXlsx(
                new ExportController.XlsxImportReq(rows)).data();
        assertEquals(0, ((Number) r2.get("inserted")).intValue());
        assertEquals(1, ((Number) r2.get("skipped")).intValue(), "重复 sku 必须跳过");
    }

    private int qtyOf(long productId) {
        return jdbc.queryForObject(
                "SELECT qty FROM stock WHERE product_id=? AND warehouse='MAIN'",
                Integer.class, productId);
    }
}
