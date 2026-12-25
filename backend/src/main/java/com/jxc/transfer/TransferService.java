package com.jxc.transfer;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.BizException;
import com.jxc.mapper.TransferMapper;
import com.jxc.stock.StockService;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ThreadLocalRandom;

/**
 * 功能：跨仓调拨——中心仓出、区域仓入。
 * 数据流向：create DRAFT → SHIPPED(源仓扣) → RECEIVED(目标仓入) → COMPLETED
 * 数据形状：transfer {order_no, from_wh, to_wh, status}
 */
@Service
public class TransferService {
    private static final Map<String, Set<String>> ALLOWED = Map.of(
            "DRAFT", Set.of("SHIPPED", "CANCELLED"),
            "SHIPPED", Set.of("RECEIVED", "CANCELLED"),
            "RECEIVED", Set.of("COMPLETED"),
            "COMPLETED", Set.of(),
            "CANCELLED", Set.of()
    );

    private final TransferMapper transfer;
    private final AuditService audit;
    private final StockService stock;

    public TransferService(TransferMapper transfer, AuditService audit, StockService stock) {
        this.transfer = transfer;
        this.audit = audit;
        this.stock = stock;
    }

    /** 仓库主数据白名单（与 schema.sql warehouse 种子一致）。 */
    private static final Set<String> VALID_WH = Set.of("MAIN", "SZ", "BJ");

    @Transactional
    public Map<String, Object> create(String fromWh, String toWh,
                                      List<ItemReq> items, String actor) {
        AuthContext.require(Role.OPERATOR);
        if (items == null || items.isEmpty()) {
            throw BizException.badRequest("调拨明细不能为空");
        }
        if (fromWh == null || toWh == null || fromWh.equals(toWh)) {
            throw BizException.badRequest("调出/调入仓不能相同");
        }
        if (!VALID_WH.contains(fromWh) || !VALID_WH.contains(toWh)) {
            throw BizException.badRequest("仓库不存在，仅支持中心仓 MAIN / 华南仓 SZ / 华北仓 BJ");
        }
        for (ItemReq it : items) {
            if (it.productId() == null || it.productId() <= 0 || it.qty() <= 0) {
                throw BizException.badRequest("调拨商品与数量必须有效");
            }
        }
        String no = "TR" + System.currentTimeMillis()
                + String.format("%03d", ThreadLocalRandom.current().nextInt(1000));
        transfer.insertOrder(no, fromWh, toWh, "DRAFT", actor);
        Long id = transfer.selectIdByOrderNo(no);
        for (ItemReq it : items) {
            transfer.insertItem(id, it.productId(), it.qty());
        }
        audit.write(actor, "TRANSFER_CREATE", "transfer_order", no, null, fromWh + "->" + toWh);
        return get(no);
    }

    @Transactional
    public Map<String, Object> transition(String orderNo, String to, String actor) {
        AuthContext.require(Role.OPERATOR);
        // MyBatis：不存在返回 null（原 queryForMap 抛异常）
        Map<String, Object> row = transfer.selectForTransition(orderNo);
        if (row == null) {
            throw BizException.notFound("调拨单不存在: " + orderNo);
        }
        String from = (String) row.get("status");
        if (!ALLOWED.getOrDefault(from, Set.of()).contains(to)) {
            throw BizException.conflict("当前状态不允许该操作（" + cn(from) + " → " + cn(to) + "）");
        }

        long orderId = ((Number) row.get("id")).longValue();
        if ("SHIPPED".equals(to)) {
            for (ItemReq it : itemsOf(orderId)) {
                String wh = String.valueOf(row.get("from_wh"));
                Map<String, Object> st = stock.get(it.productId(), wh);
                long ver = ((Number) st.get("version")).longValue();
                int have = ((Number) st.get("qty")).intValue();
                if (have < it.qty()) {
                    throw BizException.conflict("源仓库存不足：需要 " + it.qty() + "，当前 " + have);
                }
                if (!stock.deductWithVersion(it.productId(), wh, it.qty(), ver, "TRANSFER", orderNo)) {
                    throw BizException.conflict("调拨并发冲突，请重试");
                }
            }
        }
        if ("RECEIVED".equals(to)) {
            for (ItemReq it : itemsOf(orderId)) {
                stock.receive(it.productId(), String.valueOf(row.get("to_wh")), it.qty(),
                        "TRANSFER", orderNo);
            }
        }

        transfer.updateStatus(row.get("id"), to);
        audit.write(actor, "TRANSFER_TRANSITION", "transfer_order", orderNo, from, to);
        return Map.of("orderNo", orderNo, "from", from, "to", to);
    }

    public List<Map<String, Object>> list() {
        AuthContext.requireLogin();
        List<Map<String, Object>> rows = transfer.selectList();
        return rows.stream().map(r -> Map.<String, Object>of(
                "orderNo", r.get("order_no"),
                "fromWh", r.get("from_wh"),
                "toWh", r.get("to_wh"),
                "status", r.get("status"))).toList();
    }

    public Map<String, Object> get(String orderNo) {
        AuthContext.requireLogin();
        List<Map<String, Object>> rows = transfer.selectByOrderNo(orderNo);
        if (rows.isEmpty()) {
            throw BizException.notFound("调拨单不存在: " + orderNo);
        }
        Map<String, Object> r = rows.get(0);
        return Map.of(
                "orderNo", r.get("order_no"),
                "fromWh", r.get("from_wh"),
                "toWh", r.get("to_wh"),
                "status", r.get("status"),
                "createdBy", r.get("created_by"));
    }

    /** 明细行 → ItemReq（MyBatis 返回 Map，Java 侧转 record）。 */
    private List<ItemReq> itemsOf(long orderId) {
        return transfer.selectItems(orderId).stream()
                .map(r -> new ItemReq(
                        ((Number) r.get("product_id")).longValue(),
                        ((Number) r.get("qty")).intValue()))
                .toList();
    }

    static String cn(String s) {
        return switch (s == null ? "" : s) {
            case "DRAFT" -> "草稿";
            case "SHIPPED" -> "已发出";
            case "RECEIVED" -> "已收货";
            case "COMPLETED" -> "已完成";
            case "CANCELLED" -> "已取消";
            default -> s;
        };
    }

    public record ItemReq(Long productId, int qty) {}
}
