package com.jxc.sale;

import com.jxc.audit.AuditService;
import com.jxc.common.BizException;
import com.jxc.finance.FinanceService;
import com.jxc.gl.GlService;
import com.jxc.mapper.SaleMapper;
import com.jxc.purchase.PurchaseService;
import com.jxc.hot.HotService;
import com.jxc.stock.StockService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ThreadLocalRandom;

/**
 * 功能：销售状态机 + 出库乐观锁扣库存 + 触发应收。
 * 数据流向：create DRAFT → APPROVED → SHIPPED（deductWithVersion）→ Finance.onShipped → COMPLETED
 *          影响行数=0 → 409（冲突或不足）。
 */
@Service
public class SaleService {
    private static final Logger log = LoggerFactory.getLogger(SaleService.class);

    private static final Map<String, Set<String>> ALLOWED = Map.of(
            "DRAFT", Set.of("APPROVED", "CANCELLED"),
            "APPROVED", Set.of("SHIPPED", "CANCELLED"),
            "SHIPPED", Set.of("COMPLETED", "RETURNED"),
            "COMPLETED", Set.of("RETURNED"),
            "RETURNED", Set.of(),
            "CANCELLED", Set.of()
    );

    private final SaleMapper sale;
    private final AuditService audit;
    private final StockService stock;
    private final FinanceService finance;
    private final GlService gl;
    private final com.jxc.store.StoreScope storeScope;
    private final HotService hot;

    public SaleService(SaleMapper sale, AuditService audit, StockService stock,
                       FinanceService finance, GlService gl, com.jxc.store.StoreScope storeScope,
                       HotService hot) {
        this.sale = sale;
        this.audit = audit;
        this.stock = stock;
        this.finance = finance;
        this.gl = gl;
        this.storeScope = storeScope;
        this.hot = hot;
    }

    @Transactional
    public Map<String, Object> create(String customer, List<PurchaseService.ItemReq> items, String actor) {
        if (items == null || items.isEmpty()) {
            throw BizException.badRequest("销售明细不能为空");
        }
        String orderNo = nextOrderNo("SO");
        BigDecimal total = BigDecimal.valueOf(
                items.stream().mapToDouble(i -> i.qty() * i.price().doubleValue()).sum());
        // 行级权限：门店用户开单自动挂本店（ADMIN/未绑定 → NULL 全局）
        Long storeId = storeScope.currentStoreId();
        sale.insertOrder(orderNo, customer, "DRAFT", total, actor, storeId);
        Long orderId = sale.selectIdByOrderNo(orderNo);
        for (PurchaseService.ItemReq it : items) {
            sale.insertItem(orderId, it.productId(), it.qty(), it.price());
        }
        audit.write(actor, "SALE_CREATE", "sale_order", orderNo, null, "DRAFT amt=" + total);
        return Map.of("id", orderId, "orderNo", orderNo, "status", "DRAFT", "totalAmt", total);
    }

    /** 状态枚举 → 展示中文（错误提示用）。 */
    static String cn(String s) {
        return switch (s == null ? "" : s) {
            case "DRAFT" -> "待审批";
            case "APPROVED" -> "已审批";
            case "SHIPPED" -> "已出库";
            case "COMPLETED" -> "已完成";
            case "CANCELLED" -> "已取消";
            case "RETURNED" -> "已退货";
            default -> s;
        };
    }

    /** 单号：时间戳 + 3 位随机，避免同毫秒并发撞号。 */
    static String nextOrderNo(String prefix) {
        return prefix + System.currentTimeMillis()
                + String.format("%03d", ThreadLocalRandom.current().nextInt(1000));
    }

    @Transactional
    public Map<String, Object> transition(String orderNo, String to, String actor) {
        // MyBatis：不存在返回 null（原 queryForMap 抛异常）——单据不存在直接 404
        Map<String, Object> row = sale.selectForTransition(orderNo);
        if (row == null) {
            throw BizException.notFound("销售单不存在: " + orderNo);
        }
        String from = (String) row.get("status");
        Set<String> next = ALLOWED.getOrDefault(from, Set.of());
        if (!next.contains(to)) {
            throw BizException.conflict("当前状态不允许该操作（" + cn(from) + " → " + cn(to) + "）");
        }

        if ("SHIPPED".equals(to)) {
            List<Map<String, Object>> its = sale.selectItems(row.get("id"));
            for (Map<String, Object> it : its) {
                long productId = ((Number) it.get("product_id")).longValue();
                int qty = ((Number) it.get("qty")).intValue();
                Map<String, Object> st = stock.get(productId, "MAIN");
                long version = ((Number) st.get("version")).longValue();
                int have = ((Number) st.get("qty")).intValue();
                if (have < qty) {
                    throw BizException.conflict("库存不足：需要 " + qty + " 件，当前仅剩 " + have + " 件");
                }
                boolean ok = stock.deductWithVersion(productId, "MAIN", qty, version, "SALE", orderNo);
                if (!ok) {
                    throw BizException.conflict("库存刚被其他人修改，请重试");
                }
                hot.onSale(productId, qty);  // 出库即上榜（ZSet 热度榜）
            }
            // 促销真联动（补完⑦）：满减落 discount 列并按折后挂应收；赠品真实扣库存+0 元明细行
            BigDecimal gross = (BigDecimal) row.get("total_amt");
            BigDecimal discount = BigDecimal.ZERO;
            List<Map<String, Object>> activePromos = sale.selectActivePromos();
            for (Map<String, Object> pr : activePromos) {
                BigDecimal th = (BigDecimal) pr.get("threshold_amt");
                if (gross.compareTo(th) < 0) {
                    continue;
                }
                if ("REDUCE".equals(String.valueOf(pr.get("promo_type")))) {
                    discount = discount.add((BigDecimal) pr.get("off_amt"));
                } else if (pr.get("gift_product_id") != null) {
                    // 赠品「库存有才送」：扣不动就跳过并记审计，不阻断主单
                    long giftPid = ((Number) pr.get("gift_product_id")).longValue();
                    int giftQty = ((Number) pr.getOrDefault("gift_qty", 1)).intValue();
                    try {
                        Map<String, Object> gst = stock.get(giftPid, "MAIN");
                        long gv = ((Number) gst.get("version")).longValue();
                        int gh = ((Number) gst.get("qty")).intValue();
                        if (gh >= giftQty && stock.deductWithVersion(
                                giftPid, "MAIN", giftQty, gv, "SALE_GIFT", orderNo)) {
                            sale.insertGiftItem(row.get("id"), giftPid, giftQty);
                            audit.write(actor, "PROMO_GIFT", "sale_order", orderNo, null,
                                    pr.get("name") + " x" + giftQty);
                        } else {
                            audit.write(actor, "PROMO_GIFT_SKIP", "sale_order", orderNo, null,
                                    pr.get("name") + " 赠品库存不足");
                        }
                    } catch (BizException e) {
                        audit.write(actor, "PROMO_GIFT_SKIP", "sale_order", orderNo, null,
                                pr.get("name") + " " + e.getMessage());
                    }
                }
            }
            if (discount.compareTo(gross) > 0) {
                discount = gross;
            }
            if (discount.signum() > 0) {
                sale.updateDiscount(row.get("id"), discount);
                audit.write(actor, "PROMO_REDUCE", "sale_order", orderNo, null,
                        "discount=" + discount);
            }
            BigDecimal payable = gross.subtract(discount);

            // 出库成功 → 自动挂应收（财务闭环，按折后金额）+ 总账分录 + 自动建配送单（批次⑧）
            finance.onShipped(orderNo, String.valueOf(row.get("customer")), payable);
            gl.onShipped(orderNo, payable, actor);
            Integer dl = sale.countDelivery(orderNo);
            if (dl == null || dl == 0) {
                sale.insertDelivery(
                        "DL-" + System.currentTimeMillis()
                                + String.format("%03d", ThreadLocalRandom.current().nextInt(1000)),
                        orderNo);
            }
        }

        if ("RETURNED".equals(to)) {
            // 退货：把已出库数量加回中心仓
            List<Map<String, Object>> its = sale.selectItems(row.get("id"));
            for (Map<String, Object> it : its) {
                long productId = ((Number) it.get("product_id")).longValue();
                int qty = ((Number) it.get("qty")).intValue();
                stock.receive(productId, "MAIN", qty, "SALE_RETURN", orderNo);
            }
            // 应收冲销：已收部分不自动退钱，状态保持由财务处理（演示：仅提示）
        }

        sale.updateStatus(row.get("id"), to);
        audit.write(actor, "SALE_TRANSITION", "sale_order", orderNo, from, to);
        log.info("sale transition {} {} -> {} actor={}", orderNo, from, to, actor);
        var resp = new java.util.HashMap<String, Object>();
        resp.put("orderNo", orderNo);
        resp.put("from", from);
        resp.put("to", to);
        resp.put("customer", row.get("customer"));
        if ("SHIPPED".equals(to)) {
            List<Map<String, Object>> shipped = sale.selectFirstItem(row.get("id"));
            if (!shipped.isEmpty()) {
                long pid = ((Number) shipped.get(0).get("product_id")).longValue();
                Map<String, Object> st = stock.get(pid, "MAIN");
                resp.put("stockQty", st.get("qty"));
                resp.put("stockVersion", st.get("version"));
                resp.put("productId", pid);
            }
        }
        return resp;
    }

    /** 销售列表；storeId 非空时行级过滤（只看本店单）。 */
    public List<Map<String, Object>> list(Long storeId) {
        return sale.selectList(storeId);
    }
}
