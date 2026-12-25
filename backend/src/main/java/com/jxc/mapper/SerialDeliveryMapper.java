package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.util.List;
import java.util.Map;

/**
 * 功能：序列号 + 配送域数据访问（MyBatis XML 映射）。
 * 数据流向：SerialService SN 出入库追踪 · DeliveryController 配送状态机 → stock_serial/delivery 表
 * 数据形状：trace → [{serial_no, status, warehouse, product_name}]
 */
public interface SerialDeliveryMapper {

    // ===== 序列号 =====

    /** 入库生成 SN。 */
    int insertSerial(@Param("serialNo") String serialNo, @Param("productId") long productId,
                     @Param("warehouse") String warehouse, @Param("refType") String refType,
                     @Param("refId") String refId);

    /** 出库候选（IN_STOCK 前 n 个）。 */
    List<Map<String, Object>> selectInStock(@Param("productId") long productId,
                                            @Param("warehouse") String warehouse, @Param("n") int n);

    /** 标 SOLD。 */
    int markSold(@Param("id") Object id, @Param("refId") String refId);

    /** 退货候选（按 ref_id）。 */
    List<Map<String, Object>> selectSoldByRef(@Param("refId") String refId);

    /** 标退货 IN_STOCK。 */
    int markReturned(@Param("id") Object id);

    /** SN 追踪。 */
    List<Map<String, Object>> selectTrace(@Param("serialNo") String serialNo);

    /** 按商品列 SN。 */
    List<Map<String, Object>> selectByProduct(@Param("productId") long productId,
                                              @Param("limit") int limit);

    // ===== 配送 =====

    /** 配送单列表（kw 可选）。 */
    List<Map<String, Object>> selectDeliveryList(@Param("kw") String like);

    /** 配送单状态（状态机取单）。 */
    List<Map<String, Object>> selectStatusByNo(@Param("no") String no);

    /** 状态流转。 */
    int updateDeliveryStatus(@Param("no") String no, @Param("status") String status);

    /** 签收（带 signed_at）。 */
    int signDelivery(@Param("no") String no);

    /** 在途搜索（配送单号/销售单号）。 */
    List<Map<String, Object>> searchDelivery(@Param("like") String like);
}
