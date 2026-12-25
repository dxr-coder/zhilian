package com.jxc.api;

import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.Result;
import com.jxc.purchase.PurchaseService;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/**
 * 功能：采购接口（状态机 + 金额阈值审批门禁）。
 * 数据流向：POST /api/purchase（operator+）→ create；transition ORDERED 前 ApprovalService.assertCanPass
 */
@RestController
@RequestMapping("/api/purchase")
public class PurchaseController {
    private final PurchaseService purchase;

    public PurchaseController(PurchaseService purchase) {
        this.purchase = purchase;
    }

    public record CreateReq(String supplier, List<PurchaseService.ItemReq> items) {}

    @PostMapping
    public Result<Map<String, Object>> create(@RequestBody CreateReq req) {
        var user = AuthContext.require(Role.OPERATOR);
        return Result.ok(purchase.create(req.supplier(), req.items(), user.username()));
    }

    public record TransitionReq(String to) {}

    @PostMapping("/{orderNo}/transition")
    public Result<Map<String, Object>> transition(@PathVariable String orderNo,
                                                  @RequestBody TransitionReq req) {
        var user = AuthContext.require(Role.OPERATOR);
        return Result.ok(purchase.transition(orderNo, req.to(), user.username()));
    }

    public record FromSuggestReq(Long productId, Integer qty) {}

    /** AI 补货建议一键转采购草稿。 */
    @PostMapping("/from-suggest")
    public Result<Map<String, Object>> fromSuggest(@RequestBody FromSuggestReq req) {
        var user = AuthContext.require(Role.OPERATOR);
        return Result.ok(purchase.createFromSuggest(
                req.productId(), req.qty() == null ? 1 : req.qty(), user.username()));
    }

    @GetMapping
    public Result<List<Map<String, Object>>> list() {
        AuthContext.requireLogin();
        return Result.ok(purchase.list());
    }
}
