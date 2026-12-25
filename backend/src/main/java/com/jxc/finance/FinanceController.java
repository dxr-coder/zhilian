package com.jxc.finance;

import com.jxc.auth.AuthContext;
import com.jxc.common.Result;
import org.springframework.web.bind.annotation.*;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 功能：财务接口——应收列表 / 收款 / 汇总看板。
 * 数据流向：GET /api/finance/summary → FinanceService.summary
 *          POST /api/finance/receivable/{saleNo}/pay → 收款核销（operator+）
 */
@RestController
@RequestMapping("/api/finance")
public class FinanceController {
    private final FinanceService finance;
    private final com.jxc.store.StoreScope storeScope;

    public FinanceController(FinanceService finance, com.jxc.store.StoreScope storeScope) {
        this.finance = finance;
        this.storeScope = storeScope;
    }

    @GetMapping("/receivable")
    public Result<List<Map<String, Object>>> list() {
        AuthContext.requireLogin();
        return Result.ok(finance.listReceivable(storeScope.currentStoreId()));
    }

    public record PayReq(BigDecimal amount, String method) {}

    @PostMapping("/receivable/{saleNo}/pay")
    public Result<Map<String, Object>> pay(@PathVariable String saleNo, @RequestBody PayReq req) {
        return Result.ok(finance.pay(saleNo, req.amount(), req.method()));
    }

    @GetMapping("/summary")
    public Result<Map<String, Object>> summary() {
        AuthContext.requireLogin();
        return Result.ok(finance.summary());
    }
}
