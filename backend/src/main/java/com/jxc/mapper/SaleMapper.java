package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 功能：销售域数据访问（MyBatis XML 映射）。
 * 数据流向：SaleService 开单/状态机/促销联动 → sale_order/sale_order_item/promo/delivery 表
 * 数据形状：selectForTransition → {id,status,customer,total_amt}；list(storeId) 行级过滤
 */
public interface SaleMapper {

    /** 开单。 */
    int insertOrder(@Param("orderNo") String orderNo, @Param("customer") String customer,
                    @Param("status") String status, @Param("total") BigDecimal total,
                    @Param("createdBy") String createdBy, @Param("storeId") Long storeId);

    /** 回查新单 id。 */
    Long selectIdByOrderNo(@Param("orderNo") String orderNo);

    /** 明细行。 */
    int insertItem(@Param("orderId") Long orderId, @Param("productId") Long productId,
                   @Param("qty") int qty, @Param("price") java.math.BigDecimal price);

    /** 赠品 0 元明细行。 */
    int insertGiftItem(@Param("orderId") Object orderId, @Param("productId") long productId,
                       @Param("qty") int qty);

    /** 状态机取单（含 customer/total_amt）。 */
    Map<String, Object> selectForTransition(@Param("orderNo") String orderNo);

    /** 单据明细（出库/退货遍历用）。 */
    List<Map<String, Object>> selectItems(@Param("orderId") Object orderId);

    /** 生效中的促销。 */
    List<Map<String, Object>> selectActivePromos();

    /** 满减落 discount 列。 */
    int updateDiscount(@Param("id") Object id, @Param("discount") BigDecimal discount);

    /** 是否已有配送单。 */
    Integer countDelivery(@Param("saleOrderNo") String saleOrderNo);

    /** 自动建配送单（自配）。 */
    int insertDelivery(@Param("deliveryNo") String deliveryNo, @Param("saleOrderNo") String saleOrderNo);

    /** 状态流转落库。 */
    int updateStatus(@Param("id") Object id, @Param("status") String status);

    /** 出库回执：首个明细品项。 */
    List<Map<String, Object>> selectFirstItem(@Param("orderId") Object orderId);

    /** 销售列表；storeId 非空时行级过滤。 */
    List<Map<String, Object>> selectList(@Param("storeId") Long storeId);
}
