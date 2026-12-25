package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 功能：销售发票域数据访问（MyBatis XML 映射）。
 * 数据流向：InvoiceService 开票/作废 → sales_invoice 表
 * 数据形状：get → {invoice_no, amount, tax_amount, total_amt, status}
 */
public interface InvoiceMapper {

    /** 开票取销售单。 */
    List<Map<String, Object>> selectSaleByNo(@Param("saleOrderNo") String saleOrderNo);

    /** 已开票查重（VOID 除外）。 */
    Integer countIssued(@Param("saleOrderNo") String saleOrderNo);

    /** 开票。 */
    int insertInvoice(@Param("invoiceNo") String invoiceNo, @Param("saleOrderNo") String saleOrderNo,
                      @Param("customer") Object customer, @Param("amount") BigDecimal amount,
                      @Param("taxRate") BigDecimal taxRate, @Param("taxAmount") BigDecimal taxAmount,
                      @Param("totalAmt") BigDecimal totalAmt, @Param("issuedBy") String issuedBy);

    /** 作废。 */
    int voidInvoice(@Param("id") Object id);

    /** 发票列表。 */
    List<Map<String, Object>> selectList();

    /** 发票详情（按票号）。 */
    List<Map<String, Object>> selectByNo(@Param("invoiceNo") String invoiceNo);
}
