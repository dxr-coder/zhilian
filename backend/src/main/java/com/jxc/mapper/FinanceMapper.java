package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 功能：财务域数据访问（应收/应付/返利/授信，MyBatis XML 映射）。
 * 数据流向：FinanceService 挂应收收款 · PayableController 付款计划 · CreditController 授信催收
 *          → receivable/payable/customer_credit/payment 表
 * 数据形状：summary → {total_receivable, total_paid, recovery_rate}
 */
public interface FinanceMapper {

    // ===== 应收（FinanceService）=====

    /** 挂应收幂等查重。 */
    Integer countReceivable(@Param("saleOrderNo") String saleOrderNo);

    /** 客户授信记录。 */
    List<Map<String, Object>> selectCredit(@Param("customer") String customer);

    /** 客户未收应收合计。 */
    Map<String, Object> selectUsedAmt(@Param("customer") String customer);

    /** 挂应收（到期日=今天+账期天数）。 */
    int insertReceivable(@Param("saleOrderNo") String saleOrderNo, @Param("customer") String customer,
                         @Param("totalAmt") BigDecimal totalAmt, @Param("paymentDays") int paymentDays);

    /** 收款取单。 */
    List<Map<String, Object>> selectReceivableByNo(@Param("saleOrderNo") String saleOrderNo);

    /** 收款更新。 */
    int updateReceivable(@Param("id") Object id, @Param("paidAmt") BigDecimal paidAmt,
                         @Param("status") String status);

    /** 收款流水。 */
    int insertPayment(@Param("receivableId") Object receivableId, @Param("amount") BigDecimal amount,
                      @Param("method") String method, @Param("actor") String actor);

    /** 应收列表；storeId 非空时 JOIN 销售单行级过滤。 */
    List<Map<String, Object>> selectReceivableList(@Param("storeId") Long storeId);

    /** 看板汇总。 */
    Map<String, Object> selectSummary();

    // ===== 应付（PayableController）=====

    /** 应付列表（status 可选）。 */
    List<Map<String, Object>> selectPayableList(@Param("status") String status);

    /** 付款计划（到期未付，含逾期）。 */
    List<Map<String, Object>> selectPayPlan(@Param("days") int days);

    /** 付款取单。 */
    List<Map<String, Object>> selectPayableById(@Param("id") long id);

    /** 付款更新。 */
    int updatePayable(@Param("id") long id, @Param("paidAmt") BigDecimal paidAmt,
                      @Param("status") String status);

    /** 付款流水。 */
    int insertPayablePayment(@Param("payableId") long payableId, @Param("amount") BigDecimal amount,
                             @Param("method") String method, @Param("actor") String actor);

    /** 返利记录。 */
    List<Map<String, Object>> selectRebateList();

    // ===== 授信催收（CreditController）=====

    /** 授信列表（含已占用/可用额度子查询）。 */
    List<Map<String, Object>> selectCreditList();

    /** 授信查重。 */
    Integer countCredit(@Param("customer") String customer);

    /** 调额。 */
    int updateCredit(@Param("customer") String customer, @Param("limit") BigDecimal limit,
                     @Param("days") int days);

    /** 授信新增。 */
    int insertCredit(@Param("customer") String customer, @Param("limit") BigDecimal limit,
                     @Param("days") int days);

    /** 逾期催收清单。 */
    List<Map<String, Object>> selectOverdue();
}
