package com.jxc.api;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.BizException;
import com.jxc.common.Result;
import com.jxc.mapper.FinanceMapper;
import org.springframework.web.bind.annotation.*;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 功能：客户信用（赊销额度/账期）+ 逾期应收（催收清单）（批次①）。
 * 数据流向：POST /api/credit 授信 → customer_credit 表
 *          GET /api/credit → 额度+已占用（未收应收合计）+可用额度
 *          GET /api/receivable/overdue → due_date<今天 且未收清 → overdue_list 工具/催收Agent
 *          拦截：FinanceService.onShipped 超额度 → 409（信用控制在挂应收时）
 * 数据形状：credit {customer:'苏宁杭州店', credit_limit:50000, used_amt:18000, available:32000}
 *          overdue item {sale_order_no, customer, total_amt, paid_amt, due_date, days_overdue:5}
 */
@RestController
@RequestMapping("/api/credit")
public class CreditController {
    private final FinanceMapper finance;
    private final AuditService audit;

    public CreditController(FinanceMapper finance, AuditService audit) {
        this.finance = finance;
        this.audit = audit;
    }

    /** 客户授信列表（含已占用/可用额度）。 */
    @GetMapping
    public Result<List<Map<String, Object>>> list() {
        AuthContext.requireLogin();
        return Result.ok(finance.selectCreditList());
    }

    /** 授信/调额（upsert，OPERATOR+）。 */
    @PostMapping
    public Result<Map<String, Object>> upsert(@RequestBody Map<String, Object> body) {
        var user = AuthContext.require(Role.OPERATOR);
        String customer = str(body.get("customer"));
        BigDecimal limit = dec(body.get("credit_limit"));
        int days = 30;
        try {
            days = Integer.parseInt(String.valueOf(body.getOrDefault("payment_days", 30)).trim());
        } catch (NumberFormatException ignore) {
            // 用默认 30
        }
        if (customer == null || customer.isBlank() || limit == null || limit.signum() < 0) {
            throw BizException.badRequest("customer 必填，credit_limit ≥ 0");
        }
        Integer n = finance.countCredit(customer);
        if (n != null && n > 0) {
            finance.updateCredit(customer, limit, days);
        } else {
            finance.insertCredit(customer, limit, days);
        }
        audit.write(user.username(), "CREDIT_SET", "customer_credit", customer, null,
                "limit=" + limit + " days=" + days);
        return Result.ok(Map.of("customer", customer, "credit_limit", limit, "payment_days", days));
    }

    /** 逾期应收（催收清单）：挂账到期未收清，days_overdue=逾期天数。 */
    @GetMapping("/overdue")
    public Result<List<Map<String, Object>>> overdue() {
        AuthContext.requireLogin();
        return Result.ok(finance.selectOverdue());
    }

    private static String str(Object o) {
        return o == null ? null : String.valueOf(o);
    }

    private static BigDecimal dec(Object o) {
        if (o == null) return null;
        try {
            return new BigDecimal(String.valueOf(o).trim());
        } catch (NumberFormatException e) {
            return null;
        }
    }
}
