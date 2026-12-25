package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.util.List;
import java.util.Map;

/**
 * 功能：库存域数据访问（MyBatis XML 映射）。
 * 数据流向：StockService 乐观锁扣减/入库/安全线查询 → stock/stock_flow/product 表
 * 数据形状：deductWithVersion → 1=成功 0=版本冲突或库存不足；belowSafety → [{product_id,name,qty,safety_qty}]
 * 面试要点：UPDATE 的 WHERE 同时做「数量够」与「版本匹配」= 检查+更新原子完成。
 */
public interface StockMapper {

    /** 库存查询（按仓）。 */
    List<Map<String, Object>> selectByProduct(@Param("productId") Long productId,
                                              @Param("warehouse") String warehouse);

    /** 乐观锁扣减（子查询自引用版，兼容路径）。 */
    int deductSubquery(@Param("qty") int qty, @Param("productId") Long productId,
                       @Param("warehouse") String warehouse);

    /** 带 version 的精确乐观锁扣减（主路径）。 */
    int deductWithVersion(@Param("qty") int qty, @Param("productId") Long productId,
                          @Param("warehouse") String warehouse, @Param("version") long version);

    /** 入库：存在则加（返回 0 表示行不存在，调用方补建行）。 */
    int receiveUpsert(@Param("qty") int qty, @Param("productId") Long productId,
                      @Param("warehouse") String warehouse);

    /** 库存行不存在时建行（receive 兜底）。 */
    int insertStock(@Param("productId") Long productId, @Param("warehouse") String warehouse,
                    @Param("qty") int qty);

    /** 插入库存流水。 */
    int insertFlow(@Param("productId") Long productId, @Param("warehouse") String warehouse,
                   @Param("direction") String direction, @Param("qty") int qty,
                   @Param("refType") String refType, @Param("refId") String refId);

    /** 低库存（低于安全线）。 */
    List<Map<String, Object>> selectBelowSafety();

    /** 补货建议：中心仓库存 + 近30天日均出库 + 最近动销天数。 */
    List<Map<String, Object>> selectForSuggest();

    /** 全仓库存列表。 */
    List<Map<String, Object>> selectAll();
}
