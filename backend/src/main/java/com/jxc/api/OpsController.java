package com.jxc.api;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.Result;
import com.jxc.mapper.OpsMapper;
import org.springframework.web.bind.annotation.*;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * 功能：运营聚合——ABC 分类 / 呆滞清理 / 销售目标 / 待办工作台 / 通知（批次通知（批次⑨⑩⑪）。
 * 数据流向：
 *   GET /api/stock/abc → 按库存金额累计占比切 A(≤70%)/B(≤90%)/C
 *   GET /api/stock/slow-moving → 90 天无流水且有库存
 *   GET|POST /api/target → sales_target vs 当期销售实绩
 *   GET /api/todo → 待审批/逾期/低库存/保修/盘点 聚合
 *   GET /api/notification · POST /{id}/read
 * 数据形状：abc item {sku, value, share, cum_share, abc:'A'} · target {period, target, actual, rate}
 */
@RestController
@RequestMapping("/api")
public class OpsController {
    private final OpsMapper ops;
    private final AuditService audit;

    public OpsController(OpsMapper ops, AuditService audit) {
        this.ops = ops;
        this.audit = audit;
    }

    /** ABC 分类：按库存金额降序，累计 ≤70% A、≤90% B、其余 C。 */
    @GetMapping("/stock/abc")
    public Result<List<Map<String, Object>>> abc() {
        AuthContext.requireLogin();
        List<Map<String, Object>> rows = ops.selectAbcRows();
        BigDecimal total = rows.stream()
                .map(r -> (BigDecimal) r.get("value"))
                .reduce(BigDecimal.ZERO, BigDecimal::add);
        List<Map<String, Object>> out = new ArrayList<>();
        BigDecimal cum = BigDecimal.ZERO;
        for (Map<String, Object> r : rows) {
            BigDecimal v = (BigDecimal) r.get("value");
            cum = cum.add(v);
            BigDecimal share = total.signum() == 0 ? BigDecimal.ZERO
                    : v.divide(total, 4, RoundingMode.HALF_UP);
            BigDecimal cumShare = total.signum() == 0 ? BigDecimal.ZERO
                    : cum.divide(total, 4, RoundingMode.HALF_UP);
            String abc;
            if (cumShare.compareTo(new BigDecimal("0.70")) <= 0) {
                abc = "A";
            } else if (cumShare.compareTo(new BigDecimal("0.90")) <= 0) {
                abc = "B";
            } else {
                abc = "C";
            }
            Map<String, Object> item = new LinkedHashMap<>(r);
            item.put("share", share);
            item.put("cum_share", cumShare);
            item.put("abc", abc);
            out.add(item);
        }
        return Result.ok(out);
    }

    /** 呆滞库存：有库存但 90 天无出入库流水。 */
    @GetMapping("/stock/slow-moving")
    public Result<List<Map<String, Object>>> slowMoving() {
        AuthContext.requireLogin();
        return Result.ok(ops.selectSlowMoving());
    }

    /** 目标看板：当期 target vs 实绩（SHIPPED/COMPLETED 销售额）。 */
    @GetMapping("/target")
    public Result<Map<String, Object>> target() {
        AuthContext.requireLogin();
        String period = LocalDate.now().format(DateTimeFormatter.ofPattern("yyyy-MM"));
        List<Map<String, Object>> t = ops.selectTarget(period);
        BigDecimal target = t.isEmpty() ? BigDecimal.ZERO : (BigDecimal) t.get(0).get("target_amt");
        // MyBatis：聚合查询恒返回一行
        Map<String, Object> actualRow = ops.selectActual(period);
        BigDecimal actual = new BigDecimal(String.valueOf(actualRow.get("actual")));
        BigDecimal rate = target.signum() == 0 ? BigDecimal.ZERO
                : actual.divide(target, 4, RoundingMode.HALF_UP);
        return Result.ok(Map.of(
                "period", period,
                "target", target,
                "actual", actual,
                "rate", rate,
                "gap", target.subtract(actual).max(BigDecimal.ZERO)));
    }

    /** 设置目标（OPERATOR+，upsert 当期全公司）。 */
    @PostMapping("/target")
    public Result<Map<String, Object>> setTarget(@RequestBody Map<String, Object> body) {
        var user = AuthContext.require(Role.OPERATOR);
        String period = String.valueOf(body.getOrDefault("period",
                LocalDate.now().format(DateTimeFormatter.ofPattern("yyyy-MM"))));
        BigDecimal amt = new BigDecimal(String.valueOf(body.get("target_amt")));
        Integer n = ops.countTarget(period);
        if (n != null && n > 0) {
            ops.updateTarget(period, amt);
        } else {
            ops.insertTarget(period, amt);
        }
        audit.write(user.username(), "TARGET_SET", "sales_target", period, null, "amt=" + amt);
        return Result.ok(Map.of("period", period, "target_amt", amt));
    }

    /** 提成引擎：当期达成率 → 匹配阶梯规则 → 提成 = 实绩 × 比例。 */
    @GetMapping("/commission")
    public Result<Map<String, Object>> commission() {
        AuthContext.requireLogin();
        String period = LocalDate.now().format(DateTimeFormatter.ofPattern("yyyy-MM"));
        List<Map<String, Object>> t = ops.selectTarget(period);
        BigDecimal target = t.isEmpty() ? BigDecimal.ZERO : (BigDecimal) t.get(0).get("target_amt");
        Map<String, Object> actualRow = ops.selectCommissionActual(period);
        BigDecimal actual = new BigDecimal(String.valueOf(actualRow.get("actual")));
        BigDecimal achv = target.signum() == 0 ? BigDecimal.ZERO
                : actual.divide(target, 4, RoundingMode.HALF_UP);

        List<Map<String, Object>> tiers = ops.selectCommissionTiers();
        // 匹配：达成率 ≥ min_achv 中最大的那档
        BigDecimal matchedRate = BigDecimal.ZERO;
        String matchedNote = "无规则";
        for (Map<String, Object> tier : tiers) {
            BigDecimal minA = (BigDecimal) tier.get("min_achv");
            if (achv.compareTo(minA) >= 0) {
                matchedRate = (BigDecimal) tier.get("rate");
                matchedNote = String.valueOf(tier.get("note"));
            }
        }
        BigDecimal commission = actual.multiply(matchedRate).setScale(2, RoundingMode.HALF_UP);
        return Result.ok(Map.of(
                "period", period,
                "target", target,
                "actual", actual,
                "achv_rate", achv,
                "tiers", tiers,
                "matched_rate", matchedRate,
                "matched_note", matchedNote,
                "commission", commission));
    }

    /** 调整阶梯提成规则（upsert，OPERATOR+）。 */
    @PostMapping("/commission/rule")
    public Result<Map<String, Object>> setCommissionRule(@RequestBody Map<String, Object> body) {
        var user = AuthContext.require(Role.OPERATOR);
        BigDecimal minA = new BigDecimal(String.valueOf(body.get("min_achv")));
        BigDecimal rate = new BigDecimal(String.valueOf(body.get("rate")));
        String note = String.valueOf(body.getOrDefault("note", "自定义档"));
        Integer n = ops.countCommissionRule(minA);
        if (n != null && n > 0) {
            ops.updateCommissionRule(minA, rate, note);
        } else {
            ops.insertCommissionRule(minA, rate, note);
        }
        audit.write(user.username(), "COMMISSION_RULE_SET", "commission_rule",
                minA.toPlainString(), null, "rate=" + rate);
        return Result.ok(Map.of("min_achv", minA, "rate", rate, "note", note));
    }

    /** 待办工作台：各业务口未完成事项聚合。 */
    @GetMapping("/todo")
    public Result<List<Map<String, Object>>> todo() {
        AuthContext.requireLogin();
        List<Map<String, Object>> out = new ArrayList<>();

        Integer pendingApproval = ops.countPendingApproval();
        out.add(item("APPROVAL", "待审批采购单", pendingApproval, "purchase",
                pendingApproval != null && pendingApproval > 0 ? "bad" : "ok"));

        Integer overdueAr = ops.countOverdueAr();
        out.add(item("OVERDUE", "逾期应收", overdueAr, "vendor",
                overdueAr != null && overdueAr > 0 ? "bad" : "ok"));

        Integer lowStock = ops.countLowStock();
        out.add(item("STOCK", "低于安全库存", lowStock, "inventory",
                lowStock != null && lowStock > 0 ? "warn" : "ok"));

        Integer warrantyOpen = ops.countWarrantyOpen();
        out.add(item("WARRANTY", "保修工单处理中", warrantyOpen, "quality",
                warrantyOpen != null && warrantyOpen > 0 ? "warn" : "ok"));

        Integer takes = ops.countStocktakeDraft();
        out.add(item("STOCKTAKE", "盘点进行中", takes, "quality",
                takes != null && takes > 0 ? "warn" : "ok"));

        Integer payDue = ops.countPayDue7d();
        out.add(item("PAYABLE", "7天内到期应付", payDue, "vendor",
                payDue != null && payDue > 0 ? "warn" : "ok"));

        return Result.ok(out);
    }

    /** 通知列表。 */
    @GetMapping("/notification")
    public Result<List<Map<String, Object>>> notifications() {
        AuthContext.requireLogin();
        return Result.ok(ops.selectNotifications());
    }

    /** 标记已读。 */
    @PostMapping("/notification/{id}/read")
    public Result<Map<String, Object>> readNotification(@PathVariable long id) {
        AuthContext.requireLogin();
        ops.markNotificationRead(id);
        return Result.ok(Map.of("id", id, "is_read", 1));
    }

    /** 供其他模块发通知（审批结果/预警）。 */
    public void notify(String ntype, String title, String content, String targetUrl) {
        ops.insertNotification(ntype, title, content, targetUrl);
    }

    private static Map<String, Object> item(String type, String title, Integer count,
                                            String url, String tone) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("type", type);
        m.put("title", title);
        m.put("count", count == null ? 0 : count);
        m.put("target_url", url);
        m.put("tone", tone);
        return m;
    }
}
