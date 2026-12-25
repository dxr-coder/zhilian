package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.util.List;
import java.util.Map;

/**
 * 功能：供应商域数据访问（MyBatis XML 映射）。
 * 数据流向：SupplierController 主数据/合同/比价 → supplier/supplier_contract/supplier_quote 表
 * 数据形状：selectList(kw) 模糊搜；quotes 比价升序 [{code,supplier,price,lead_days}]
 */
public interface SupplierMapper {

    /** 供应商列表（kw 可选：名称/编码/联系人模糊）。 */
    List<Map<String, Object>> selectList(@Param("kw") String like);

    /** 供应商详情。 */
    List<Map<String, Object>> selectById(@Param("id") long id);

    /** 编码查重。 */
    Integer countByCode(@Param("code") String code);

    /** 新增供应商。 */
    int insertSupplier(@Param("code") String code, @Param("name") String name,
                       @Param("contact") String contact, @Param("phone") String phone,
                       @Param("region") String region, @Param("settlementMode") String settlementMode,
                       @Param("creditDays") int creditDays);

    /** 编码回查 id。 */
    Long selectIdByCode(@Param("code") String code);

    /** 某供应商合同列表。 */
    List<Map<String, Object>> selectContracts(@Param("supplierId") long supplierId);

    /** 合同列表（kw 可选：标题/条款/返点/供应商名模糊）。 */
    List<Map<String, Object>> selectContractList(@Param("kw") String like);

    /** 供应商名回查（新增合同时提示用）。 */
    List<Map<String, Object>> selectNameById(@Param("id") long id);

    /** 合同号查重。 */
    Integer countContractByNo(@Param("contractNo") String contractNo);

    /** 新增合同。 */
    int insertContract(@Param("supplierId") long supplierId, @Param("contractNo") String contractNo,
                       @Param("contractType") String contractType, @Param("title") String title,
                       @Param("terms") String terms, @Param("rebateClause") String rebateClause,
                       @Param("startDate") String startDate, @Param("endDate") String endDate);

    /** 比价：某 SKU 各供应商报价（价格升序）。 */
    List<Map<String, Object>> selectQuotes(@Param("skuLike") String like);
}
