package com.jxc.invoice;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.BizException;
import com.jxc.mapper.InvoiceMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ThreadLocalRandom;

/**
 * 功能：销售发票——已出库开票，价税分离，可作废。
 * 数据流向：COMPLETED/SHIPPED 销售单 → issue → sales_invoice(ISSUED) + 审计
 * 数据形状：invoice {invoice_no, sale_order_no, amount, tax_amount, total_amt, status}
 */
@Service
public class InvoiceService {
    private final InvoiceMapper invoice;
    private final AuditService audit;

    public InvoiceService(InvoiceMapper invoice, AuditService audit) {
        this.invoice = invoice;
        this.audit = audit;
    }

    @Transactional
    public Map<String, Object> issue(String saleOrderNo, BigDecimal taxRate, String actor) {
        var user = AuthContext.require(Role.OPERATOR);
        List<Map<String, Object>> sales = invoice.selectSaleByNo(saleOrderNo);
        if (sales.isEmpty()) {
            throw BizException.notFound("销售单不存在: " + saleOrderNo);
        }
        Map<String, Object> sale = sales.get(0);
        String st = String.valueOf(sale.get("status"));
        if (!"SHIPPED".equals(st) && !"COMPLETED".equals(st)) {
            throw BizException.conflict("仅已出库/已完成的销售单可开票，当前：" + st);
        }
        Integer exists = invoice.countIssued(saleOrderNo);
        if (exists != null && exists > 0) {
            throw BizException.conflict("该销售单已开票");
        }

        BigDecimal total = (BigDecimal) sale.get("total_amt");
        BigDecimal rate = taxRate == null ? new BigDecimal("0.13") : taxRate;
        // 含税总额 = total；不含税 = total/(1+r)；税额 = total - 不含税
        BigDecimal amount = total.divide(BigDecimal.ONE.add(rate), 2, RoundingMode.HALF_UP);
        BigDecimal tax = total.subtract(amount);

        String invNo = "INV" + System.currentTimeMillis()
                + String.format("%03d", ThreadLocalRandom.current().nextInt(1000));
        invoice.insertInvoice(invNo, saleOrderNo, sale.get("customer"), amount, rate, tax,
                total, user.username());
        audit.write(user.username(), "INVOICE_ISSUE", "sales_invoice", invNo,
                saleOrderNo, "total=" + total);
        return get(invNo);
    }

    @Transactional
    public Map<String, Object> voidInvoice(String invoiceNo, String actor) {
        var user = AuthContext.require(Role.ADMIN);
        Map<String, Object> inv = get(invoiceNo);
        if (!"ISSUED".equals(inv.get("status"))) {
            throw BizException.conflict("仅已开票可作废");
        }
        invoice.voidInvoice(inv.get("id"));
        audit.write(user.username(), "INVOICE_VOID", "sales_invoice", invoiceNo, "ISSUED", "VOID");
        return get(invoiceNo);
    }

    public List<Map<String, Object>> list() {
        AuthContext.requireLogin();
        return invoice.selectList();
    }

    public Map<String, Object> get(String invoiceNo) {
        AuthContext.requireLogin();
        List<Map<String, Object>> rows = invoice.selectByNo(invoiceNo);
        if (rows.isEmpty()) {
            throw BizException.notFound("发票不存在: " + invoiceNo);
        }
        return rows.get(0);
    }
}
