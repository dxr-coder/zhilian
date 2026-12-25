package com.jxc.api;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.BizException;
import com.jxc.common.Result;
import com.jxc.mapper.WarrantyMapper;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 功能：保修工单（SN 绑定 + 状态机 + 在保判断）（批次⑤）。
 * 数据流向：POST /api/warranty 建单（serial→product）→ 状态机 transition（非法 409）
 *          GET /api/warranty/check?serial_no= → 在保判断（purchase_date + warranty_months）
 * 数据形状：ticket {ticket_no:'WT-2026-0001', serial_no, status:'OPEN'}
 *          check {in_warranty:true, expire_date:'2027-06-01', tickets:[...]}
 * 状态机：OPEN → PROCESSING → RESOLVED → CLOSED；中途可 CANCELLED；终态不可迁。
 */
@RestController
@RequestMapping("/api/warranty")
public class WarrantyController {
    private static final Map<String, Set<String>> ALLOWED = Map.of(
            "OPEN", Set.of("PROCESSING", "CANCELLED"),
            "PROCESSING", Set.of("RESOLVED", "CANCELLED"),
            "RESOLVED", Set.of("CLOSED"),
            "CLOSED", Set.of(),
            "CANCELLED", Set.of()
    );

    private final WarrantyMapper warranty;
    private final AuditService audit;

    public WarrantyController(WarrantyMapper warranty, AuditService audit) {
        this.warranty = warranty;
        this.audit = audit;
    }

    /** 工单列表（kw 可按序列号/客户/单号搜）。 */
    @GetMapping
    public Result<List<Map<String, Object>>> list(@RequestParam(required = false) String kw) {
        AuthContext.requireLogin();
        String like = (kw == null || kw.isBlank()) ? null : "%" + kw.trim() + "%";
        return Result.ok(warranty.selectList(like));
    }

    /** 建单：serial 必须在 stock_serial（SN 来自出入库登记）。 */
    @PostMapping
    @Transactional
    public Result<Map<String, Object>> create(@RequestBody Map<String, Object> body) {
        var user = AuthContext.require(Role.OPERATOR);
        String serial = str(body.get("serial_no"));
        String issue = str(body.get("issue"));
        if (serial == null || serial.isBlank() || issue == null || issue.isBlank()) {
            throw BizException.badRequest("serial_no/issue 不能为空");
        }
        List<Map<String, Object>> sn = warranty.selectSerial(serial);
        if (sn.isEmpty()) {
            throw BizException.notFound("序列号不存在: " + serial);
        }
        Long productId = ((Number) sn.get(0).get("product_id")).longValue();
        String ticketNo = "WT-" + System.currentTimeMillis()
                + String.format("%03d", java.util.concurrent.ThreadLocalRandom.current().nextInt(1000));
        warranty.insertTicket(ticketNo, serial, productId, str(body.get("customer")),
                str(body.get("contact")), str(body.get("purchase_date")), issue, user.username());
        audit.write(user.username(), "WARRANTY_CREATE", "warranty_ticket", ticketNo, null, serial);
        return Result.ok(Map.of("ticket_no", ticketNo, "serial_no", serial, "status", "OPEN"));
    }

    /** 状态机迁移；非法迁移 409。 */
    @PostMapping("/{ticketNo}/transition")
    @Transactional
    public Result<Map<String, Object>> transition(@PathVariable String ticketNo,
                                                  @RequestBody Map<String, Object> body) {
        var user = AuthContext.require(Role.OPERATOR);
        String to = str(body.get("to"));
        List<Map<String, Object>> rows = warranty.selectStatusByTicketNo(ticketNo);
        if (rows.isEmpty()) {
            throw BizException.notFound("工单不存在: " + ticketNo);
        }
        String from = String.valueOf(rows.get(0).get("status"));
        Set<String> allowed = ALLOWED.getOrDefault(from, Set.of());
        if (to == null || !allowed.contains(to)) {
            throw BizException.conflict("保修工单非法迁移: " + from + " → " + to);
        }
        warranty.updateStatus(ticketNo, to);
        audit.write(user.username(), "WARRANTY_TRANSITION", "warranty_ticket", ticketNo, from, to);
        return Result.ok(Map.of("ticket_no", ticketNo, "from", from, "to", to));
    }

    /**
     * 在保判断：按序列号查工单 + 商品保修期。
     * in_warranty = 最近一次购买日 + warranty_months ≥ 今天。
     */
    @GetMapping("/check")
    public Result<Map<String, Object>> check(@RequestParam String serial_no) {
        AuthContext.requireLogin();
        List<Map<String, Object>> tickets = warranty.selectTicketsBySerial(serial_no);
        if (tickets.isEmpty()) {
            // 序列号没建过工单 → 查 SN 本身是否在库/售出，给基础在保信息
            List<Map<String, Object>> sn = warranty.selectSnInfo(serial_no);
            if (sn.isEmpty()) {
                return Result.fail(404, "序列号不存在: " + serial_no);
            }
            return Result.ok(Map.of(
                    "serial_no", serial_no,
                    "found", false,
                    "in_warranty", false,
                    "note", "无工单记录；购买日起算保修，联系客服补登购买日期",
                    "product", sn.get(0)));
        }
        Map<String, Object> latest = tickets.get(0);
        int months = ((Number) latest.getOrDefault("warranty_months", 12)).intValue();
        Object purchaseDate = latest.get("purchase_date");
        boolean inWarranty = false;
        String expireDate = "未知（缺购买日期）";
        if (purchaseDate != null) {
            List<Map<String, Object>> exp = warranty.selectExpire(purchaseDate, months);
            expireDate = String.valueOf(exp.get(0).get("expire"));
            List<Map<String, Object>> chk = warranty.selectLeftDays(expireDate);
            inWarranty = ((Number) chk.get(0).get("left_days")).intValue() >= 0;
        }
        return Result.ok(Map.of(
                "serial_no", serial_no,
                "found", true,
                "in_warranty", inWarranty,
                "expire_date", expireDate,
                "ticket_count", tickets.size(),
                "tickets", tickets));
    }

    private static String str(Object o) {
        return o == null ? null : String.valueOf(o);
    }
}
