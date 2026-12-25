package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 功能：审批域数据访问（MyBatis XML 映射）。
 * 数据流向：ApprovalController 风险评估回查 · ApprovalService 阈值门禁/审批留痕
 *          → purchase_order/approval_config/approval_record 表
 * 数据形状：selectPurchaseByNo → {order_no,supplier,status,total_amt,created_by} | null
 * 面试要点：金额>阈值 且无 APPROVED 记录 → 409（服务端强制，非前端藏按钮）。
 */
public interface ApprovalMapper {

    /** 采购单回查；不存在返回 null（原 JdbcTemplate 抛 EmptyResultDataAccessException）。 */
    Map<String, Object> selectPurchaseByNo(@Param("orderNo") String orderNo);

    /** 近10单均值统计（聚合恒返回一行）。 */
    Map<String, Object> selectRecentAvgExcl(@Param("orderNo") String orderNo);

    /** 供应商近10单数量（COUNT 恒返回一行）。 */
    Integer selectSupplierRecentCount(@Param("supplier") String supplier,
                                      @Param("orderNo") String orderNo);

    /** 审批留痕查重（APPROVED 记录数）。 */
    Integer countApproved(@Param("bizType") String bizType, @Param("bizNo") String bizNo);

    /** 审批留痕插入。 */
    int insertRecord(@Param("bizType") String bizType, @Param("bizNo") String bizNo,
                     @Param("amount") BigDecimal amount, @Param("status") String status,
                     @Param("applicant") String applicant, @Param("approver") String approver,
                     @Param("comment") String comment);

    /** 审批留痕列表。 */
    List<Map<String, Object>> selectRecords(@Param("bizNo") String bizNo);

    /** 阈值配置。 */
    List<Map<String, Object>> selectConfig(@Param("bizType") String bizType);

    /** 阈值配置列表。 */
    List<Map<String, Object>> selectConfigList();

    /** 新增阈值配置。 */
    int insertConfig(@Param("bizType") String bizType, @Param("threshold") BigDecimal threshold,
                     @Param("enabled") int enabled);

    /** 改阈值。 */
    int updateConfig(@Param("bizType") String bizType, @Param("threshold") BigDecimal threshold,
                     @Param("enabled") int enabled);

    /** 审批取单（采购/销售二选一，动态表由 switch 白名单限定）。 */
    List<Map<String, Object>> selectBiz(@Param("table") String table, @Param("orderNo") String orderNo);
}
