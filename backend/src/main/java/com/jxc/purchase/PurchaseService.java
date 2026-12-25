package com.jxc.purchase;

import com.jxc.approval.ApprovalService;
import com.jxc.audit.AuditService;
import com.jxc.common.BizException;
import com.jxc.mapper.PurchaseMapper;
import com.jxc.stock.StockService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 功能：采购单状态机 + 金额阈值审批门禁。
 * 数据流向：create → DRAFT；transition(ORDERED) 前 assertCanPass（超阈值需 APPROVED）
 *          仅 RECEIVED → 入库 receive + 流水 + audit（STOCKED 只改状态，防重复入库）。
 * 状态：DRAFT→ORDERED→PARTIAL_RECEIVED→RECEIVED→STOCKED | CANCELLED；非法迁移 409。
 */
@Service
public class PurchaseService {
    private static final Logger log = LoggerFactory.getLogger(PurchaseService.class);

    private static final Map<String, Set<String>> ALLOWED = Map.of(
            "DRAFT", Set.of("ORDERED", "CANCELLED"),
            "ORDERED", Set.of("PARTIAL_RECEIVED", "RECEIVED", "CANCELLED"),
            "PARTIAL_RECEIVED", Set.of("RECEIVED", "CANCELLED"),
            "RECEIVED", Set.of("STOCKED", "RETURNED"),
            "STOCKED", Set.of("RETURNED"),
            "CANCELLED", Set.of(),
            "RETURNED", Set.of()
    );

    private final PurchaseMapper purchase;
    private final AuditService audit;
    private final StockService stock;
    private final com.jxc.feed.FeedService feedService;
    private final ApprovalService approval;

    public PurchaseService(PurchaseMapper purchase, AuditService audit, StockService stock,
                           ApprovalService approval, com.jxc.feed.FeedService feedService) {
        this.feedService = feedService;
        this.purchase = purchase;
        this.audit = audit;
        this.stock = stock;
        this.approval = approval;
    }

    public Map<String, Object> create(String supplier, List<ItemReq> items, String actor) {
        if (items == null || items.isEmpty()) {
            throw BizException.badRequest("采购明细不能为空");
        }
        String orderNo = "PO" + System.currentTimeMillis();
        BigDecimal total = BigDecimal.valueOf(
                items.stream().mapToDouble(i -> i.qty() * i.price().doubleValue()).sum());
        purchase.insertOrder(orderNo, supplier, "DRAFT", total, actor);
        Long orderId = purchase.selectIdByOrderNo(orderNo);
        for (ItemReq it : items) {
            purchase.insertItem(orderId, it.productId(), it.qty(), it.price());
        }
        audit.write(actor, "PURCHASE_CREATE", "purchase_order", orderNo, null, "DRAFT amt=" + total);
        log.info("purchase create no={} amt={} actor={}", orderNo, total, actor);
        return Map.of("id", orderId, "orderNo", orderNo, "status", "DRAFT",
                "totalAmt", total, "needApproval", approval.needApproval("PURCHASE", total));
    }

    @Transactional
    public Map<String, Object> transition(String orderNo, String to, String actor) {
        // MyBatis：不存在返回 null（原 queryForMap 抛异常）
        Map<String, Object> row = purchase.selectForTransition(orderNo);
        if (row == null) {
            throw BizException.notFound("采购单不存在: " + orderNo);
        }
        String from = (String) row.get("status");

        Set<String> next = ALLOWED.getOrDefault(from, Set.of());
        if (!next.contains(to)) {
            throw BizException.conflict("当前状态不允许该操作（" + cn(from) + " → " + cn(to) + "）");
        }

        // 金额阈值门禁：进 ORDERED 前必须已审批（服务端强制）
        if ("ORDERED".equals(to)) {
            approval.assertCanPass("PURCHASE", orderNo, (BigDecimal) row.get("total_amt"));
        }

        // 采购退货：已入库/已收货 → 扣回库存（与 receive 相反）
        if ("RETURNED".equals(to)) {
            List<Map<String, Object>> its = purchase.selectItems(row.get("id"));
            for (Map<String, Object> it : its) {
                long pid = ((Number) it.get("product_id")).longValue();
                int qty = ((Number) it.get("qty")).intValue();
                // 库存不够退也要允许业务上先记状态？按严格：不够则失败
                Map<String, Object> st = stock.get(pid, "MAIN");
                long ver = ((Number) st.get("version")).longValue();
                boolean ok = stock.deductWithVersion(pid, "MAIN", qty, ver,
                        "PURCHASE_RETURN", orderNo);
                if (!ok) {
                    throw com.jxc.common.BizException.conflict(
                            "退货扣库存失败，库存不足或版本冲突: pid=" + pid);
                }
            }
        }

        // 只在 RECEIVED 入库一次：STOCKED 是上架状态，不能再加库存（否则 RECEIVED→STOCKED 翻倍）
        if ("RECEIVED".equals(to)) {
            List<Map<String, Object>> its = purchase.selectItems(row.get("id"));
            for (Map<String, Object> it : its) {
                stock.receive(((Number) it.get("product_id")).longValue(),
                        "MAIN", ((Number) it.get("qty")).intValue(),
                        "PURCHASE", orderNo);
            }
        }

        purchase.updateStatus(row.get("id"), to);
        audit.write(actor, "PURCHASE_TRANSITION", "purchase_order", orderNo, from, to);
        // 关注 Feed：入库成功 → 给关注该供应商的用户推到货动态（黑马同构）
        if ("RECEIVED".equals(to)) {
            try {
                String supplier = String.valueOf(row.get("supplier"));
                java.util.List<Map<String, Object>> sup = purchase.selectSupplierIdByName(supplier);
                if (!sup.isEmpty()) {
                    feedService.publishArrival(supplier, orderNo,
                            ((Number) sup.get(0).get("id")).longValue());
                }
            } catch (Exception fe) {
                log.warn("feed publish fail: {}", fe.getMessage());
            }
        }
        log.info("purchase transition {} {} -> {} actor={}", orderNo, from, to, actor);
        return Map.of("orderNo", orderNo, "from", from, "to", to);
    }

    public List<Map<String, Object>> list() {
        return purchase.selectList();
    }

    /**
     * AI 补货建议 → 采购草稿（DRAFT）。价格取商品售价；超阈值仍走审批。
     * 数据流向：suggest.product_id+qty → 查 unit_price → INSERT DRAFT supplier=智能补货
     */
    @Transactional
    public Map<String, Object> createFromSuggest(Long productId, int qty, String actor) {
        if (productId == null || qty <= 0) {
            throw com.jxc.common.BizException.badRequest("建议参数无效");
        }
        // MyBatis：商品不存在返回 null（原 queryForMap 抛异常）
        Map<String, Object> prod = purchase.selectProductForSuggest(productId);
        if (prod == null) {
            throw BizException.notFound("商品不存在: " + productId);
        }
        java.math.BigDecimal price = (java.math.BigDecimal) prod.get("unit_price");
        if (price == null) {
            price = java.math.BigDecimal.ONE;
        }
        String supplier = "智能补货";
        java.math.BigDecimal total = price.multiply(java.math.BigDecimal.valueOf(qty));
        String orderNo = "PO" + System.currentTimeMillis();
        purchase.insertOrder(orderNo, supplier, "DRAFT", total, actor);
        Long orderId = purchase.selectIdByOrderNo(orderNo);
        purchase.insertItem(orderId, productId, qty, price);
        audit.write(actor, "AI_SUGGEST_PO", "purchase_order", orderNo, null,
                "from suggest product=" + productId + " qty=" + qty);
        log.info("suggest->po {} pid={} qty={} amt={} actor={}", orderNo, productId, qty, total, actor);
        return Map.of("id", orderId, "orderNo", orderNo, "status", "DRAFT",
                "totalAmt", total, "product", prod.get("name"),
                "needApproval", approval.needApproval("PURCHASE", total));
    }

    /** 明细请求：productId, qty, price */
    public record ItemReq(Long productId, int qty, java.math.BigDecimal price) {}

    /** 状态枚举 → 展示中文（错误提示用）。 */
    static String cn(String s) {
        return switch (s == null ? "" : s) {
            case "DRAFT" -> "草稿";
            case "ORDERED" -> "已下单";
            case "PARTIAL_RECEIVED" -> "部分到货";
            case "RECEIVED" -> "已收货";
            case "STOCKED" -> "已入库";
            case "CANCELLED" -> "已取消";
            case "RETURNED" -> "已退货";
            default -> s;
        };
    }
}
