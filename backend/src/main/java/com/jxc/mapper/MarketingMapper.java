package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.util.List;
import java.util.Map;

/**
 * 功能：营销域数据访问（热度榜/秒杀/促销/报价，MyBatis XML 映射）。
 * 数据流向：HotService 热榜 · SeckillService 秒杀 · PromoController 报价促销 → product/promo/price_rule 表
 * 数据形状：hotFallbackTop → [{product_id, sku, name, hot_score}]
 */
public interface MarketingMapper {

    /** 热榜回查商品简要信息。 */
    List<Map<String, Object>> selectProductBrief(@Param("id") long id);

    /** 热榜 Redis 挂降级：近30天出库流水汇总 TopN。 */
    List<Map<String, Object>> hotFallbackTop(@Param("n") int n);

    /** 秒杀活动列表。 */
    List<Map<String, Object>> selectSeckillList();

    /** 秒杀活动回查（抢资格）。 */
    Map<String, Object> selectSeckillById(@Param("id") long id);

    /** 秒杀单幂等查重。 */
    Integer countSeckillOrder(@Param("orderNo") String orderNo);

    /** 秒杀单落库。 */
    int insertSeckillOrder(@Param("orderNo") String orderNo, @Param("activityId") long activityId,
                           @Param("productId") long productId, @Param("qty") int qty,
                           @Param("unitPrice") java.math.BigDecimal unitPrice,
                           @Param("buyer") String buyer);

    /** 秒杀单记失败。 */
    int markSeckillFailed(@Param("orderNo") String orderNo);

    /** 活动商品/价格回查（Consumer 解析用）。 */
    Map<String, Object> selectSeckillProduct(@Param("id") long id);

    /** 建活动取商品价。 */
    Map<String, Object> selectProductForSeckill(@Param("id") long id);

    /** 建秒杀活动。 */
    int insertSeckillActivity(@Param("productId") long productId, @Param("title") String title,
                              @Param("origPrice") java.math.BigDecimal origPrice,
                              @Param("seckillPrice") java.math.BigDecimal seckillPrice,
                              @Param("stock") int stock, @Param("startAt") String startAt,
                              @Param("endAt") String endAt);

    /** 建活动后回查 id。 */
    Long selectMaxSeckillId();

    /** 报价：按 SKU 查商品。 */
    List<Map<String, Object>> selectProductBySku(@Param("sku") String sku);

    /** 报价：等级价（满足起批量的最优价）。 */
    List<Map<String, Object>> selectPriceRules(@Param("productId") long productId,
                                               @Param("level") String level, @Param("qty") int qty);

    /** 报价：生效促销（含赠品商品 JOIN）。 */
    List<Map<String, Object>> selectPromosWithGift();

    /** 促销列表。 */
    List<Map<String, Object>> selectPromoList();

    /** 等级价列表（sku 可选模糊）。 */
    List<Map<String, Object>> selectPriceRuleList(@Param("skuLike") String like);
}
