package com.jxc.api;

import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.Result;
import com.jxc.purchase.PurchaseService;
import com.jxc.sale.SaleService;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/**
 * 功能：销售接口（出库乐观锁 + 生成应收）。
 * 数据流向：POST /api/sale（operator+）→ SaleService.create；transition SHIPPED → 扣库存 + Finance.onShipped
 * 身份：一律取 JWT（AuthContext），不再信 body.actor。
 */
@RestController
@RequestMapping("/api/sale")
public class SaleController {
    private final SaleService sale;
    private final com.jxc.store.StoreScope storeScope;

    public SaleController(SaleService sale, com.jxc.store.StoreScope storeScope) {
        this.sale = sale;
        this.storeScope = storeScope;
    }

    public record CreateReq(String customer, List<PurchaseService.ItemReq> items) {}

    @PostMapping
    public Result<Map<String, Object>> create(@RequestBody CreateReq req) {
        var user = AuthContext.require(Role.OPERATOR);
        return Result.ok(sale.create(req.customer(), req.items(), user.username()));
    }

    public record TransitionReq(String to) {}

    @PostMapping("/{orderNo}/transition")
    public Result<Map<String, Object>> transition(@PathVariable String orderNo,
                                                  @RequestBody TransitionReq req) {
        var user = AuthContext.require(Role.OPERATOR);
        return Result.ok(sale.transition(orderNo, req.to(), user.username()));
    }

    @GetMapping
    public Result<List<Map<String, Object>>> list() {
        AuthContext.requireLogin();
        return Result.ok(sale.list(storeScope.currentStoreId()));
    }
}
