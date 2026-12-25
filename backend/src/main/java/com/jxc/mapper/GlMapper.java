package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 功能：总账域数据访问（MyBatis XML 映射）。
 * 数据流向：GlService 凭证分录/试算平衡/期间锁 → gl_entry/gl_account/gl_period_lock 表
 * 数据形状：trialBalance → [{code,name,type,total_dr,total_cr,balance}]
 * 面试要点：D3 期间锁——结账后 postVoucher 409 禁止入账。
 */
public interface GlMapper {

    /** 插入凭证分录行。 */
    int insertEntry(@Param("voucherNo") String voucherNo, @Param("entryDate") java.time.LocalDate entryDate,
                    @Param("code") String code, @Param("debit") BigDecimal debit,
                    @Param("credit") BigDecimal credit, @Param("refType") String refType,
                    @Param("refId") String refId, @Param("remark") String remark,
                    @Param("createdBy") String createdBy);

    /** 试算平衡。 */
    List<Map<String, Object>> selectTrialBalance();

    /** 最近分录。 */
    List<Map<String, Object>> selectRecentEntries(@Param("limit") int limit);

    /** 期间是否已锁。 */
    List<Map<String, Object>> selectPeriodLock(@Param("period") String period);

    /** 期间状态。 */
    List<Map<String, Object>> selectPeriodState(@Param("period") String period);

    /** 结账（upsert）。 */
    int lockPeriod(@Param("period") String period, @Param("user") String user);

    /** 反结账。 */
    int unlockPeriod(@Param("period") String period, @Param("user") String user);
}
