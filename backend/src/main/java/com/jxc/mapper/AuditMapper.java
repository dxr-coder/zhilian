package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.util.List;
import java.util.Map;

/**
 * 功能：审计日志域数据访问（MyBatis XML 映射）。
 * 数据流向：AuditService 哈希链写入/校验/查询 → audit_log 表
 * 数据形状：selectLastRowHash（FOR UPDATE 锁末行）；recent 模糊过滤
 * 面试要点：row_hash=SHA256(prev|actor|action|target|before|after) 哈希链防篡改。
 */
public interface AuditMapper {

    /** 锁末行取链尾哈希（FOR UPDATE 防并发分叉）。 */
    List<Map<String, Object>> selectLastRowHash();

    /** 带链插入。 */
    int insertWithChain(@Param("actor") String actor, @Param("action") String action,
                        @Param("targetType") String targetType, @Param("targetId") String targetId,
                        @Param("beforeVal") String beforeVal, @Param("afterVal") String afterVal,
                        @Param("prevHash") String prevHash, @Param("rowHash") String rowHash);

    /** 降级插入（V3 迁移前无链列）。 */
    int insertLegacy(@Param("actor") String actor, @Param("action") String action,
                     @Param("targetType") String targetType, @Param("targetId") String targetId,
                     @Param("beforeVal") String beforeVal, @Param("afterVal") String afterVal);

    /** 全量链行（升序，校验用）。 */
    List<Map<String, Object>> selectChainRows();

    /** 最近审计。 */
    List<Map<String, Object>> selectRecent(@Param("limit") int limit);

    /** 模糊过滤（actor/action 组合）。 */
    List<Map<String, Object>> selectFiltered(@Param("limit") int limit,
                                             @Param("actorLike") String actorLike,
                                             @Param("actionLike") String actionLike);
}
