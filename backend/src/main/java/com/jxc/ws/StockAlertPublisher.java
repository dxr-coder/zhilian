package com.jxc.ws;

import com.jxc.mapper.OpsMapper;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/**
 * 功能：低库存预警发布器——库存变动后查安全线，越线则 WebSocket 广播 + 落通知。
 * 数据流向：StockService receive/deduct 后 → checkAndPush(productId)
 *          → 低于安全线 → StockAlertWs.broadcast + notification 表
 */
@Component
public class StockAlertPublisher {
    private final OpsMapper ops;

    public StockAlertPublisher(OpsMapper ops) {
        this.ops = ops;
    }

    /** 检查某商品库存是否低于安全线，是则推送。 */
    public void checkAndPush(long productId) {
        List<Map<String, Object>> rows = ops.selectLowStock(productId);
        if (rows.isEmpty()) {
            return;
        }
        Map<String, Object> r = rows.get(0);
        String name = String.valueOf(r.get("name"));
        int qty = ((Number) r.get("qty")).intValue();
        int safety = ((Number) r.get("safety_qty")).intValue();
        String json = "{\"type\":\"LOW_STOCK\",\"product\":\"" + escape(name)
                + "\",\"qty\":" + qty + ",\"safety\":" + safety + "}";
        StockAlertWs.broadcast(json);
        ops.insertNotification(
                "STOCK", "低库存预警：" + name,
                "中心仓库存 " + qty + "，低于安全线 " + safety, "inventory");
    }

    private static String escape(String s) {
        return s.replace("\\", "\\\\").replace("\"", "\\\"");
    }
}
