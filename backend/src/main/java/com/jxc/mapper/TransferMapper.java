package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.util.List;
import java.util.Map;

/**
 * 功能：调拨域数据访问（MyBatis XML 映射）。
 * 数据流向：TransferService 跨仓调拨状态机 → transfer_order/transfer_item 表
 * 数据形状：selectForTransition → {id,from_wh,to_wh,status}；selectItems → [{product_id,qty}]
 */
public interface TransferMapper {

    /** 开调拨单。 */
    int insertOrder(@Param("orderNo") String orderNo, @Param("fromWh") String fromWh,
                    @Param("toWh") String toWh, @Param("status") String status,
                    @Param("createdBy") String createdBy);

    /** 回查新单 id。 */
    Long selectIdByOrderNo(@Param("orderNo") String orderNo);

    /** 明细行。 */
    int insertItem(@Param("orderId") Long orderId, @Param("productId") Long productId,
                   @Param("qty") int qty);

    /** 状态机取单。 */
    Map<String, Object> selectForTransition(@Param("orderNo") String orderNo);

    /** 明细（出/入仓遍历）。 */
    List<Map<String, Object>> selectItems(@Param("orderId") long orderId);

    /** 状态流转落库。 */
    int updateStatus(@Param("id") Object id, @Param("status") String status);

    /** 调拨单列表。 */
    List<Map<String, Object>> selectList();

    /** 调拨单详情（按单号）。 */
    List<Map<String, Object>> selectByOrderNo(@Param("orderNo") String orderNo);
}
