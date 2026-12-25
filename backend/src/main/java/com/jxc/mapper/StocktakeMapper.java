package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.util.List;
import java.util.Map;

/**
 * 功能：盘点域数据访问（MyBatis XML 映射）。
 * 数据流向：StocktakeController 快照/录实盘/确认调账 → stocktake/stocktake_item/stock 表
 * 数据形状：selectHeadByNo → {id,stocktake_no,status,warehouse,...}；diff 行 {product_id,system_qty,actual_qty,diff}
 */
public interface StocktakeMapper {

    /** 盘点单列表（近20）。 */
    List<Map<String, Object>> selectList();

    /** 盘点单头（按单号）。 */
    List<Map<String, Object>> selectHeadByNo(@Param("no") String no);

    /** 差异行明细。 */
    List<Map<String, Object>> selectItems(@Param("stocktakeId") long stocktakeId);

    /** 新建盘点单头。 */
    int insertHead(@Param("no") String no, @Param("warehouse") String warehouse,
                   @Param("createdBy") String createdBy);

    /** 快照回查新单 id。 */
    Long selectIdByNo(@Param("no") String no);

    /** 快照：把指定仓库存灌入盘点行。 */
    int insertItemsFromStock(@Param("stocktakeId") Long stocktakeId,
                             @Param("warehouse") String warehouse);

    /** 盘点行数。 */
    Integer countItems(@Param("stocktakeId") Long stocktakeId);

    /** 录实盘数。 */
    int updateActual(@Param("stocktakeId") Object stocktakeId, @Param("productId") Long productId,
                     @Param("actual") int actual);

    /** 单行差异（actual - system）。 */
    Integer selectDiff(@Param("stocktakeId") Object stocktakeId,
                       @Param("productId") Long productId);

    /** 未录实盘行数。 */
    Integer countMissing(@Param("stocktakeId") long stocktakeId);

    /** 差异不为 0 的行。 */
    List<Map<String, Object>> selectDiffRows(@Param("stocktakeId") long stocktakeId);

    /** 调账：qty+diff, version+1。 */
    int adjustStock(@Param("diff") int diff, @Param("productId") long productId,
                    @Param("warehouse") String warehouse);

    /** 调账流水（ADJUST）。 */
    int insertAdjustFlow(@Param("productId") long productId, @Param("warehouse") String warehouse,
                         @Param("diff") int diff, @Param("refId") String refId,
                         @Param("remark") String remark);

    /** 确认盘点单。 */
    int confirm(@Param("id") Object id);

    /** 取消盘点单。 */
    int cancel(@Param("id") Object id);
}
