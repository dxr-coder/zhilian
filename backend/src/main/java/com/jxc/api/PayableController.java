package com.jxc.api;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.BizException;
import com.jxc.common.Result;
import com.jxc.mapper.FinanceMapper;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 功能：应付账款 + 付款 + 返利对账（批次①，应收的镜像）。
 * 数据流向：采购入库挂应付 → POST /{id}/pay 扣减 + payable_payment 流水 + 审计
 *          GET /plan?days=7 → 付款计划（到期未付）→ payplan Agent
 *          GET /rebate → 返利记录 → rebate_check 工具
 * 数据形状：payable {purchase_order_no:'PO-2026-0001', total_amt:18000, paid_amt:6000, status:'PARTIAL', due_date:'2026-12-20'}
 *          plan item {purchase_order_no, supplier, left_amt, due_date, days_to_due:-3}
 */
@RestController
@RequestMapping("/api/payable")
public class PayableController {
    private final FinanceMapper finance;
    private final AuditService audit;

    public PayableController(FinanceMapper finance, AuditService audit) {
        this.finance = finance;
        this.audit = audit;
    }

    /** 应付列表（status 可选 OPEN/PARTIAL/PAID）。 */
    @GetMapping
    public Result<List<Map<String, Object>>> list(@RequestParam(required = false) String status) {
        AuthContext.requireLogin();
        String st = (status == null || status.isBlank())
                ? null : status.trim().toUpperCase();
        return Result.ok(finance.selectPayableList(st));
    }

    /**
     * 付款计划：未付清且 due_date ≤ 今天+days 的应付（含已逾期，days_to_due 负数=已逾期）。
     * payplan Agent / payable_list 工具的数据源。
     */
    @GetMapping("/plan")
    public Result<List<Map<String, Object>>> plan(@RequestParam(defaultValue = "7") int days) {
        AuthContext.requireLogin();
        return Result.ok(finance.selectPayPlan(days));
    }

    /**
     * 付款：金额 ≤ 剩余应付；付完 status=PAID。
     * 数据流向：POST body{amount,method} → 校验 → payable + payable_payment + 审计。
     */
    @PostMapping("/{id}/pay")
    @Transactional
    public Result<Map<String, Object>> pay(@PathVariable long id, @RequestBody Map<String, Object> body) {
        var user = AuthContext.require(Role.OPERATOR);
        BigDecimal amount = dec(body.get("amount"));
        if (amount == null || amount.signum() <= 0) {
            throw BizException.badRequest("付款金额必须 > 0");
        }
        List<Map<String, Object>> rows = finance.selectPayableById(id);
        if (rows.isEmpty()) {
            throw BizException.notFound("应付不存在: " + id);
        }
        Map<String, Object> r = rows.get(0);
        String st = String.valueOf(r.get("status"));
        if ("PAID".equals(st)) {
            throw BizException.conflict("已全额付清: " + r.get("purchase_order_no"));
        }
        BigDecimal total = (BigDecimal) r.get("total_amt");
        BigDecimal paid = (BigDecimal) r.get("paid_amt");
        BigDecimal left = total.subtract(paid);
        if (amount.compareTo(left) > 0) {
            throw BizException.conflict("超额付款: 剩余 " + left + "，实付 " + amount);
        }
        BigDecimal newPaid = paid.add(amount);
        String newStatus = newPaid.compareTo(total) >= 0 ? "PAID" : "PARTIAL";
        finance.updatePayable(id, newPaid, newStatus);
        finance.insertPayablePayment(id, amount,
                str(body.get("method")) == null ? "TRANSFER" : str(body.get("method")),
                user.username());
        audit.write(user.username(), "AP_PAY", "payable", String.valueOf(r.get("purchase_order_no")),
                "paid=" + paid + "/" + st, "paid=" + newPaid + "/" + newStatus);
        return Result.ok(Map.of(
                "purchase_order_no", r.get("purchase_order_no"),
                "paid_amt", newPaid, "status", newStatus,
                "amount", amount, "by", user.username()));
    }

    /** 返利记录列表（rebate_check 工具数据源）。 */
    @GetMapping("/rebate")
    public Result<List<Map<String, Object>>> rebate() {
        AuthContext.requireLogin();
        return Result.ok(finance.selectRebateList());
    }

    private static BigDecimal dec(Object o) {
        if (o == null) return null;
        try {
            return new BigDecimal(String.valueOf(o).trim());
        } catch (NumberFormatException e) {
            return null;
        }
    }

    private static String str(Object o) {
        return o == null ? null : String.valueOf(o);
    }
}
