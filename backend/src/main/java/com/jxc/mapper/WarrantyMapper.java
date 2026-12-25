package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.util.List;
import java.util.Map;

/**
 * 功能：保修工单域数据访问（MyBatis XML 映射）。
 * 数据流向：WarrantyController 建单/状态机/在保判断 → warranty_ticket/stock_serial/product 表
 * 数据形状：check → {in_warranty, expire_date, tickets:[...]}
 */
public interface WarrantyMapper {

    /** 工单列表（kw 可选：序列号/客户/单号模糊）。 */
    List<Map<String, Object>> selectList(@Param("kw") String like);

    /** SN 回查商品。 */
    List<Map<String, Object>> selectSerial(@Param("serialNo") String serialNo);

    /** 建单。 */
    int insertTicket(@Param("ticketNo") String ticketNo, @Param("serialNo") String serialNo,
                     @Param("productId") Long productId, @Param("customer") String customer,
                     @Param("contact") String contact, @Param("purchaseDate") String purchaseDate,
                     @Param("issue") String issue, @Param("createdBy") String createdBy);

    /** 状态机取状态。 */
    List<Map<String, Object>> selectStatusByTicketNo(@Param("ticketNo") String ticketNo);

    /** 状态机落库。 */
    int updateStatus(@Param("ticketNo") String ticketNo, @Param("status") String status);

    /** 按序列号查工单（在保判断）。 */
    List<Map<String, Object>> selectTicketsBySerial(@Param("serialNo") String serialNo);

    /** 无工单时查 SN 基础信息。 */
    List<Map<String, Object>> selectSnInfo(@Param("serialNo") String serialNo);

    /** 购买日 + 保修月数 → 到期日。 */
    List<Map<String, Object>> selectExpire(@Param("purchaseDate") Object purchaseDate,
                                           @Param("months") int months);

    /** 到期日距今天数。 */
    List<Map<String, Object>> selectLeftDays(@Param("expireDate") String expireDate);
}
