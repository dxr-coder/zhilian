package com.jxc.stock;

import com.jxc.audit.AuditService;
import com.jxc.common.BizException;
import com.jxc.common.RedisCacheService;
import com.jxc.mapper.StockMapper;
import com.jxc.ws.StockAlertPublisher;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import java.util.List;
import java.util.Map;

/**
 * 库存服务：乐观锁扣减 + 流水 + 安全库存查询。
 * 数据流向：
 *   deduct()  -> StockMapper.deductSubquery（版本子查询原子扣减）
 *               影响行数=0 -> 409(并发冲突或库存不足) / 否则 insertFlow(OUT)
 *   receive() -> receiveUpsert 反向加 + version+1；行不存在则 insertStock 建行
 *   写成功后 -> 删缓存(A) + 低库存 WebSocket 预警(C)
 * 面试要点：WHERE 里同时做「数量够」和「版本匹配」= 检查+更新原子完成。
 */
@Service
public class StockService {
    private final StockMapper stock;
    private final AuditService audit;
    private final RedisCacheService cache;
    private final StockAlertPublisher alerter;

    public StockService(StockMapper stock, AuditService audit,
                        RedisCacheService cache, StockAlertPublisher alerter) {
        this.stock = stock;
        this.audit = audit;
        this.cache = cache;
        this.alerter = alerter;
    }

    /**
     * 写路径统一收口：删缓存 + 低库存推送。
     * 必须放在【事务提交后】执行——Redis 等待/通知写入若在事务内，会拉长行锁持有时间，
     * 拖垮并发扣库存（50 线程测试曾因此只剩 2 次成功）。
     */
    private void afterWrite(long productId) {
        if (TransactionSynchronizationManager.isSynchronizationActive()) {
            TransactionSynchronizationManager.registerSynchronization(
                    new TransactionSynchronization() {
                        @Override
                        public void afterCommit() {
                            doAfterWrite(productId);
                        }
                    });
        } else {
            doAfterWrite(productId);
        }
    }

    private void doAfterWrite(long productId) {
        try {
            cache.evict(cache.stockKey(productId, "MAIN"));
            cache.evict(cache.stockKey(productId, "SZ"));
            cache.evict(cache.stockKey(productId, "BJ"));
            alerter.checkAndPush(productId);
        } catch (Exception e) {
            // 预警/缓存失败绝不影响主业务
        }
    }

    public Map<String, Object> get(Long productId, String warehouse) {
        List<Map<String, Object>> rows = stock.selectByProduct(productId, warehouse);
        if (rows.isEmpty()) {
            throw BizException.notFound("库存不存在");
        }
        return rows.get(0);
    }

    /**
     * 乐观锁扣减（销售出库用）。
     * @return true=扣成功；false=版本冲突或库存不足（调用方转 409）
     */
    @Transactional
    public boolean deduct(Long productId, String warehouse, int qty, String refType, String refId) {
        int updated = stock.deductSubquery(qty, productId, warehouse);
        // H2/MySQL 子查询自引用在部分版本受限——改用两步：先查版本再条件更新
        if (updated == 0) {
            // 回退方案：直接带 version 条件（由调用方先 get 拿 version）
            return false;
        }
        stock.insertFlow(productId, warehouse, "OUT", qty, refType, refId);
        audit.write("system", "STOCK_DEDUCT", "stock",
                productId + "@" + warehouse, null, "-" + qty);
        afterWrite(productId);
        return true;
    }

    /** 带 version 的精确乐观锁扣减（主路径，避免子查询兼容问题）。 */
    @Transactional
    public boolean deductWithVersion(Long productId, String warehouse, int qty,
                                     long version, String refType, String refId) {
        int updated = stock.deductWithVersion(qty, productId, warehouse, version);
        if (updated == 0) {
            return false; // 调用方：重查一次判断是库存不足还是并发冲突
        }
        stock.insertFlow(productId, warehouse, "OUT", qty, refType, refId);
        audit.write("system", "STOCK_DEDUCT", "stock",
                productId + "@" + warehouse, "v" + version, "-qty" + qty);
        afterWrite(productId);
        return true;
    }

    @Transactional
    public void receive(Long productId, String warehouse, int qty, String refType, String refId) {
        int updated = stock.receiveUpsert(qty, productId, warehouse);
        if (updated == 0) {
            // 库存行不存在则创建
            stock.insertStock(productId, warehouse, qty);
        }
        stock.insertFlow(productId, warehouse, "IN", qty, refType, refId);
        audit.write("system", "STOCK_RECEIVE", "stock",
                productId + "@" + warehouse, null, "+" + qty);
        afterWrite(productId);
    }

    /** 低库存预警：qty < safety_qty */
    public List<Map<String, Object>> belowSafety() {
        return stock.selectBelowSafety();
    }

    /**
     * 补货建议输入：中心仓真实库存 + 近30天日均出库 + 最近动销天数。
     * 数据流向：product×stock(MAIN)×stock_flow → [{product_id,name,qty,safety_qty,daily_avg,last_move_days}]
     */
    public List<Map<String, Object>> listForSuggest() {
        return stock.selectForSuggest();
    }

    /** 全仓库存列表（分仓视图）。 */
    public List<Map<String, Object>> listAll() {
        return stock.selectAll();
    }
}
