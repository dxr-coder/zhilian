package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 功能：商品域数据访问（主数据 CRUD + CSV/Excel 交换，MyBatis XML 映射）。
 * 数据流向：ProductService 商品维护 · ExportController 导入导出 → product/stock 表
 * 数据形状：product {id,sku,name,category,unit_price,cost_price,safety_qty,enabled}
 */
public interface ProductMapper {

    /** 商品列表。 */
    List<Map<String, Object>> selectList();

    /** 商品详情。 */
    List<Map<String, Object>> selectById(@Param("id") long id);

    /** SKU 查重。 */
    Integer countBySku(@Param("sku") String sku);

    /** 新增商品。 */
    int insertProduct(@Param("sku") String sku, @Param("name") String name,
                      @Param("category") String category, @Param("unitPrice") BigDecimal unitPrice,
                      @Param("costPrice") BigDecimal costPrice, @Param("safetyQty") int safetyQty);

    /** SKU 回查 id。 */
    Long selectIdBySku(@Param("sku") String sku);

    /** 新商品建中心仓库存行（幂等）。 */
    int insertStockIfAbsent(@Param("productId") Long productId);

    /** 改商品。 */
    int updateProduct(@Param("id") long id, @Param("name") Object name,
                      @Param("category") Object category, @Param("unitPrice") Object unitPrice,
                      @Param("costPrice") Object costPrice, @Param("safetyQty") Object safetyQty,
                      @Param("enabled") Object enabled);

    /** 导出用（启用中的商品）。 */
    List<Map<String, Object>> selectForExport();
}
