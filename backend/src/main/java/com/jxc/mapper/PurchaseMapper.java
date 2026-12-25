package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 功能：采购域数据访问（MyBatis XML 映射）。
 * 数据流向：PurchaseService 开单/状态机/AI补货 → purchase_order/purchase_order_item/supplier/product 表
 * 数据形状：selectForTransition → {id,status,total_amt}；createFromSuggest 取 {name,unit_price}
 */
public interface PurchaseMapper {

    /** 开单。 */
    int insertOrder(@Param("orderNo") String orderNo, @Param("supplier") String supplier,
                    @Param("status") String status, @Param("total") BigDecimal total,
                    @Param("createdBy") String createdBy);

    /** 回查新单 id。 */
    Long selectIdByOrderNo(@Param("orderNo") String orderNo);

    /** 明细行。 */
    int insertItem(@Param("orderId") Long orderId, @Param("productId") Long productId,
                   @Param("qty") int qty, @Param("price") BigDecimal price);

    /** 状态机取单。 */
    Map<String, Object> selectForTransition(@Param("orderNo") String orderNo);

    /** 单据明细（退货/收货遍历用）。 */
    List<Map<String, Object>> selectItems(@Param("orderId") Object orderId);

    /** 状态流转落库。 */
    int updateStatus(@Param("id") Object id, @Param("status") String status);

    /** 供应商按名回查（到货 Feed）。 */
    List<Map<String, Object>> selectSupplierIdByName(@Param("name") String name);

    /** 采购单列表。 */
    List<Map<String, Object>> selectList();

    /** AI 补货建议取商品价。 */
    Map<String, Object> selectProductForSuggest(@Param("id") Long id);
}
