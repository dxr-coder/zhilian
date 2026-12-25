package com.jxc.finance;

import com.jxc.audit.AuditService;
import com.jxc.gl.GlService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.BizException;
import com.jxc.mapper.FinanceMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 功能：财务最小闭环——出库生成应收，收款核销，看板回款率。
 * 数据流向：SaleService SHIPPED → FinanceService.onShipped 写 receivable
 *          POST /pay → 更新 paid_amt + payment 流水 + audit
 *          GET /summary → 总应收/已收/回款率
 * 数据形状：receivable {sale_order_no, total_amt:18000, paid_amt:6000, status:PARTIAL}
 *          summary    {total_receivable, total_paid, recovery_rate:0.333}
 */
@Service
public class FinanceService {
    private final FinanceMapper finance;
    private final AuditService audit;
    private final GlService gl;

    public FinanceService(FinanceMapper finance, AuditService audit, GlService gl) {
        this.finance = finance;
        this.audit = audit;
        this.gl = gl;
    }

    /** 销售出库时自动挂应收（幂等：同一销售单只挂一次）。含信用额度拦截 + 账期到期日。 */
    @Transactional
    public void onShipped(String saleNo, String customer, BigDecimal totalAmt) {
        Integer n = finance.countReceivable(saleNo);
        if (n != null && n > 0) {
            return;
        }
        // 信用控制：客户有授信记录时，未收应收合计 + 本单 > 额度 → 409 拒绝挂账（赊销拦截）
        int paymentDays = 30;
        List<Map<String, Object>> credit = finance.selectCredit(customer);
        if (!credit.isEmpty()) {
            BigDecimal limit = (BigDecimal) credit.get(0).get("credit_limit");
            paymentDays = ((Number) credit.get(0).get("payment_days")).intValue();
            if (limit != null && limit.signum() > 0) {
                Map<String, Object> used = finance.selectUsedAmt(customer);
                BigDecimal usedAmt = new BigDecimal(String.valueOf(used.get("used")));
                if (usedAmt.add(totalAmt).compareTo(limit) > 0) {
                    throw BizException.conflict("超出信用额度: 客户 " + customer
                            + " 额度 " + limit + "，已占用 " + usedAmt + "，本单 " + totalAmt);
                }
            }
        }
        finance.insertReceivable(saleNo, customer, totalAmt, paymentDays);
        audit.write("system", "AR_CREATE", "receivable", saleNo, null,
                "amt=" + totalAmt + " customer=" + customer + " due_days=" + paymentDays);
    }

    /** 收款：金额 ≤ 剩余应收；全收完 status=PAID。 */
    @Transactional
    public Map<String, Object> pay(String saleNo, BigDecimal amount, String method) {
        var user = AuthContext.require(Role.OPERATOR);
        if (amount == null || amount.signum() <= 0) {
            throw BizException.badRequest("收款金额必须 > 0");
        }
        List<Map<String, Object>> rows = finance.selectReceivableByNo(saleNo);
        if (rows.isEmpty()) {
            throw BizException.notFound("应收不存在（销售单未出库）: " + saleNo);
        }
        Map<String, Object> r = rows.get(0);
        String st = String.valueOf(r.get("status"));
        if ("PAID".equals(st)) {
            throw BizException.conflict("已全额收款: " + saleNo);
        }
        BigDecimal total = (BigDecimal) r.get("total_amt");
        BigDecimal paid = (BigDecimal) r.get("paid_amt");
        BigDecimal left = total.subtract(paid);
        if (amount.compareTo(left) > 0) {
            throw BizException.conflict("超额收款: 剩余 " + left + "，实收 " + amount);
        }
        BigDecimal newPaid = paid.add(amount);
        String newStatus = newPaid.compareTo(total) >= 0 ? "PAID" : "PARTIAL";
        finance.updateReceivable(r.get("id"), newPaid, newStatus);
        finance.insertPayment(r.get("id"), amount,
                method == null ? "TRANSFER" : method, user.username());
        gl.onPayment(saleNo, amount, user.username());
        audit.write(user.username(), "AR_PAY", "receivable", saleNo,
                "paid=" + paid + "/" + st, "paid=" + newPaid + "/" + newStatus);
        return Map.of("saleNo", saleNo, "paidAmt", newPaid, "status", newStatus,
                "amount", amount, "by", user.username());
    }

    /** 应收列表；storeId 非空时只看本店销售挂的应收（行级权限）。 */
    public List<Map<String, Object>> listReceivable(Long storeId) {
        return finance.selectReceivableList(storeId);
    }

    /** 看板：总应收 / 已收 / 未收 / 回款率。 */
    public Map<String, Object> summary() {
        Map<String, Object> s = finance.selectSummary();
        BigDecimal total = new BigDecimal(String.valueOf(s.get("total_receivable")));
        BigDecimal paid = new BigDecimal(String.valueOf(s.get("total_paid")));
        BigDecimal rate = total.signum() == 0
                ? BigDecimal.ZERO
                : paid.divide(total, 4, java.math.RoundingMode.HALF_UP);
        return Map.of(
                "total_receivable", total,
                "total_paid", paid,
                "total_open", total.subtract(paid),
                "recovery_rate", rate,
                "receivable_cnt", s.get("cnt"));
    }
}
