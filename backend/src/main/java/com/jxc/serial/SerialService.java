package com.jxc.serial;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.common.BizException;
import com.jxc.mapper.SerialDeliveryMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * 功能：序列号管理——高价值单品出入库登记与追踪。
 * 数据流向：入库 receive → 生成 SN；出库 → SOLD；退货 → IN_STOCK
 * 数据形状：serial {serial_no, product_id, status: IN_STOCK/SOLD/RETURNED}
 */
@Service
public class SerialService {
    private final SerialDeliveryMapper serial;
    private final AuditService audit;

    public SerialService(SerialDeliveryMapper serial, AuditService audit) {
        this.serial = serial;
        this.audit = audit;
    }

    /** 入库时为指定商品生成 n 个序列号。 */
    @Transactional
    public List<String> receive(long productId, String warehouse, int n, String refType, String refId) {
        List<String> out = new ArrayList<>();
        for (int i = 0; i < n; i++) {
            String sn = "SN" + System.currentTimeMillis() + String.format("%04d", i)
                    + String.format("%03d", (int) (Math.random() * 1000));
            serial.insertSerial(sn, productId, warehouse, refType, refId);
            out.add(sn);
        }
        audit.write("system", "SERIAL_RECEIVE", "stock_serial", String.valueOf(productId),
                null, "x" + n + "@" + warehouse);
        return out;
    }

    /** 出库：把该商品在该仓的 IN_STOCK 标成 SOLD（数量不足则全标并返回实际数）。 */
    @Transactional
    public int markSold(long productId, String warehouse, int n, String refId) {
        List<Map<String, Object>> rows = serial.selectInStock(productId, warehouse, n);
        for (Map<String, Object> r : rows) {
            serial.markSold(r.get("id"), refId);
        }
        if (!rows.isEmpty()) {
            audit.write("system", "SERIAL_SOLD", "stock_serial", refId,
                    String.valueOf(rows.size()), "SOLD");
        }
        return rows.size();
    }

    /** 退货：SOLD → IN_STOCK。 */
    @Transactional
    public int markReturned(String refId) {
        List<Map<String, Object>> rows = serial.selectSoldByRef(refId);
        for (Map<String, Object> r : rows) {
            serial.markReturned(r.get("id"));
        }
        if (!rows.isEmpty()) {
            audit.write("system", "SERIAL_RETURN", "stock_serial", refId,
                    String.valueOf(rows.size()), "IN_STOCK");
        }
        return rows.size();
    }

    public List<Map<String, Object>> trace(String serialNo) {
        AuthContext.requireLogin();
        List<Map<String, Object>> rows = serial.selectTrace(serialNo);
        if (rows.isEmpty()) {
            throw BizException.notFound("序列号不存在: " + serialNo);
        }
        return rows;
    }

    public List<Map<String, Object>> listByProduct(long productId, int limit) {
        AuthContext.requireLogin();
        return serial.selectByProduct(productId, Math.max(1, Math.min(limit, 50)));
    }
}
