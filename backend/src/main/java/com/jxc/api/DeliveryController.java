package com.jxc.api;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.BizException;
import com.jxc.common.Result;
import com.jxc.mapper.SerialDeliveryMapper;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 功能：配送物流——销售出库自动建配送单，状态机签收（批次⑧）。
 * 数据流向：SaleService SHIPPED → DeliveryService.create（自动）
 *          POST /{no}/transition PICKED→IN_TRANSIT→SIGNED；GET /search 按销售单/单号查
 * 数据形状：delivery {delivery_no:'DL-...', sale_order_no:'SO...', status:'IN_TRANSIT'}
 * 状态机：PICKED → IN_TRANSIT → SIGNED；可 CANCELLED（终态外不可迁 → 409）
 */
@RestController
@RequestMapping("/api/delivery")
public class DeliveryController {
    private static final Map<String, Set<String>> ALLOWED = Map.of(
            "PICKED", Set.of("IN_TRANSIT", "CANCELLED"),
            "IN_TRANSIT", Set.of("SIGNED", "CANCELLED"),
            "SIGNED", Set.of(),
            "CANCELLED", Set.of()
    );

    private final SerialDeliveryMapper delivery;
    private final AuditService audit;

    public DeliveryController(SerialDeliveryMapper delivery, AuditService audit) {
        this.delivery = delivery;
        this.audit = audit;
    }

    /** 配送单列表（kw 可按配送单号/销售单号/承运商搜）。 */
    @GetMapping
    public Result<List<Map<String, Object>>> list(@RequestParam(required = false) String kw) {
        AuthContext.requireLogin();
        String like = (kw == null || kw.isBlank()) ? null : "%" + kw.trim() + "%";
        return Result.ok(delivery.selectDeliveryList(like));
    }

    /** 状态机迁移；非法 409。 */
    @PostMapping("/{no}/transition")
    @Transactional
    public Result<Map<String, Object>> transition(@PathVariable String no,
                                                  @RequestBody Map<String, Object> body) {
        var user = AuthContext.require(Role.OPERATOR);
        String to = String.valueOf(body.get("to"));
        List<Map<String, Object>> rows = delivery.selectStatusByNo(no);
        if (rows.isEmpty()) {
            throw BizException.notFound("配送单不存在: " + no);
        }
        String from = String.valueOf(rows.get(0).get("status"));
        if (!ALLOWED.getOrDefault(from, Set.of()).contains(to)) {
            throw BizException.conflict("配送非法迁移: " + from + " → " + to);
        }
        if ("SIGNED".equals(to)) {
            delivery.signDelivery(no);
        } else {
            delivery.updateDeliveryStatus(no, to);
        }
        audit.write(user.username(), "DELIVERY_TRANSITION", "delivery", no, from, to);
        return Result.ok(Map.of("delivery_no", no, "from", from, "to", to));
    }

    /** 在途查询：按销售单或配送单号。delivery_status 工具数据源。 */
    @GetMapping("/search")
    public Result<Map<String, Object>> search(@RequestParam(required = false) String kw) {
        AuthContext.requireLogin();
        String like = kw == null || kw.isBlank() ? "%" : "%" + kw.trim() + "%";
        List<Map<String, Object>> rows = delivery.searchDelivery(like);
        if (rows.isEmpty()) {
            return Result.fail(404, "没有匹配的配送单: " + kw);
        }
        return Result.ok(Map.of("count", rows.size(), "items", rows));
    }
}
