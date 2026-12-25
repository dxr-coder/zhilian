package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 功能：运营域数据访问（ABC/呆滞/目标提成/待办/通知/低库存，MyBatis XML 映射）。
 * 数据流向：OpsController 聚合看板 · StockAlertPublisher 越线检查 → stock/sales_target/notification 表
 * 数据形状：abc item {sku, value, share, cum_share, abc:'A'}；todo 6 项聚合
 */
public interface OpsMapper {

    /** 低库存越线检查（中心仓 qty &lt; safety_qty）。 */
    List<Map<String, Object>> selectLowStock(@Param("productId") long productId);

    /** 落站内通知。 */
    int insertNotification(@Param("ntype") String ntype, @Param("title") String title,
                           @Param("content") String content, @Param("targetUrl") String targetUrl);

    /** ABC 分类基础数据（库存金额降序）。 */
    List<Map<String, Object>> selectAbcRows();

    /** 呆滞库存（90 天无流水）。 */
    List<Map<String, Object>> selectSlowMoving();

    /** 当期销售目标。 */
    List<Map<String, Object>> selectTarget(@Param("period") String period);

    /** 当期实绩（SHIPPED/COMPLETED）。 */
    Map<String, Object> selectActual(@Param("period") String period);

    /** 目标查重。 */
    Integer countTarget(@Param("period") String period);

    /** 改目标。 */
    int updateTarget(@Param("period") String period, @Param("amt") BigDecimal amt);

    /** 设目标。 */
    int insertTarget(@Param("period") String period, @Param("amt") BigDecimal amt);

    /** 提成实绩（扣 discount）。 */
    Map<String, Object> selectCommissionActual(@Param("period") String period);

    /** 提成阶梯规则。 */
    List<Map<String, Object>> selectCommissionTiers();

    /** 阶梯查重。 */
    Integer countCommissionRule(@Param("minAchv") BigDecimal minAchv);

    /** 改阶梯。 */
    int updateCommissionRule(@Param("minAchv") BigDecimal minAchv, @Param("rate") BigDecimal rate,
                             @Param("note") String note);

    /** 增阶梯。 */
    int insertCommissionRule(@Param("minAchv") BigDecimal minAchv, @Param("rate") BigDecimal rate,
                             @Param("note") String note);

    /** 待办：待审批采购单。 */
    Integer countPendingApproval();

    /** 待办：逾期应收。 */
    Integer countOverdueAr();

    /** 待办：低库存。 */
    Integer countLowStock();

    /** 待办：保修处理中。 */
    Integer countWarrantyOpen();

    /** 待办：盘点进行中。 */
    Integer countStocktakeDraft();

    /** 待办：7 天内到期应付。 */
    Integer countPayDue7d();

    /** 通知列表。 */
    List<Map<String, Object>> selectNotifications();

    /** 标记已读。 */
    int markNotificationRead(@Param("id") long id);
}
