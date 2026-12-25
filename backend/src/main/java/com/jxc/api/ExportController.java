package com.jxc.api;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.BizException;
import com.jxc.common.Result;
import com.jxc.mapper.ProductMapper;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.apache.poi.ss.usermodel.*;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;

/**
 * 功能：数据交换——CSV 导出（Excel 可直接打开）+ 商品批量导入（批次⑫）。
 * 数据流向：GET /api/export/products → text/csv；POST /api/import/products {csv} → 逐行 INSERT（跳过重复 sku）
 * 数据形状：csv 首行 sku,name,category,unit_price,cost_price,safety_qty
 *          import {inserted:3, skipped:1}
 */
@RestController
@RequestMapping("/api")
public class ExportController {
    private final ProductMapper product;
    private final AuditService audit;

    public ExportController(ProductMapper product, AuditService audit) {
        this.product = product;
        this.audit = audit;
    }

    /** 商品 CSV 导出（带 UTF-8 BOM，Excel 打开不乱码）。 */
    @GetMapping("/export/products")
    public ResponseEntity<String> exportProducts() {
        AuthContext.require(Role.OPERATOR); // D2：批量导出需 OPERATOR+（viewer 只读不可批量拉数）
        List<Map<String, Object>> rows = product.selectForExport();
        StringBuilder sb = new StringBuilder("﻿sku,name,category,unit_price,cost_price,safety_qty,unit,box_size\n");
        for (Map<String, Object> r : rows) {
            sb.append(csv(r.get("sku"))).append(',')
                    .append(csv(r.get("name"))).append(',')
                    .append(csv(r.get("category"))).append(',')
                    .append(r.get("unit_price")).append(',')
                    .append(r.get("cost_price")).append(',')
                    .append(r.get("safety_qty")).append(',')
                    .append(csv(r.get("unit"))).append(',')
                    .append(r.get("box_size")).append('\n');
        }
        return ResponseEntity.ok()
                .header(HttpHeaders.CONTENT_DISPOSITION, "attachment; filename=products.csv")
                .contentType(new MediaType("text", "csv", StandardCharsets.UTF_8))
                .body(sb.toString());
    }

    public record ImportReq(String csv) {}

    /** 商品批量导入：首行表头，跳过已有 sku（幂等）。 */
    @PostMapping("/import/products")
    public Result<Map<String, Object>> importProducts(@RequestBody ImportReq req) {
        var user = AuthContext.require(Role.OPERATOR);
        if (req.csv() == null || req.csv().isBlank()) {
            throw BizException.badRequest("csv 内容为空");
        }
        String[] lines = req.csv().replace("\r", "").split("\n");
        int inserted = 0;
        int skipped = 0;
        int bad = 0;
        for (int i = 0; i < lines.length; i++) {
            String line = lines[i].trim();
            if (line.isEmpty()) {
                continue;
            }
            if (i == 0 && line.toLowerCase().startsWith("sku")) {
                continue; // 表头
            }
            String[] cols = line.split(",", -1);
            if (cols.length < 6 || cols[0].isBlank()) {
                bad++;
                continue;
            }
            String sku = cols[0].trim();
            Integer dup = product.countBySku(sku);
            if (dup != null && dup > 0) {
                skipped++;
                continue;
            }
            try {
                product.insertProduct(sku, cols[1].trim(), cols[2].trim(),
                        new BigDecimal(cols[3].trim()), new BigDecimal(cols[4].trim()),
                        Integer.parseInt(cols[5].trim()));
                inserted++;
            } catch (RuntimeException e) {
                bad++;
            }
        }
        audit.write(user.username(), "IMPORT_PRODUCTS", "product", null, null,
                "inserted=" + inserted + " skipped=" + skipped + " bad=" + bad);
        return Result.ok(Map.of("inserted", inserted, "skipped", skipped, "bad", bad));
    }

    // ========== ② Excel 二进制（.xlsx）导入导出 ==========

    /** 商品 XLSX 导出（Excel 原生格式，非 CSV）。 */
    @GetMapping("/export/products.xlsx")
    public ResponseEntity<byte[]> exportProductsXlsx() throws Exception {
        AuthContext.require(Role.OPERATOR); // D2：批量导出需 OPERATOR+（viewer 只读不可批量拉数）
        List<Map<String, Object>> rows = product.selectForExport();
        try (XSSFWorkbook wb = new XSSFWorkbook()) {
            Sheet sh = wb.createSheet("products");
            String[] cols = {"sku", "name", "category", "unit_price", "cost_price",
                    "safety_qty", "unit", "box_size"};
            Row head = sh.createRow(0);
            for (int i = 0; i < cols.length; i++) {
                head.createCell(i).setCellValue(cols[i]);
            }
            int r = 1;
            for (Map<String, Object> row : rows) {
                Row xr = sh.createRow(r++);
                xr.createCell(0).setCellValue(str(row.get("sku")));
                xr.createCell(1).setCellValue(str(row.get("name")));
                xr.createCell(2).setCellValue(str(row.get("category")));
                xr.createCell(3).setCellValue(Double.parseDouble(String.valueOf(row.get("unit_price"))));
                xr.createCell(4).setCellValue(Double.parseDouble(String.valueOf(row.get("cost_price"))));
                xr.createCell(5).setCellValue(((Number) row.get("safety_qty")).intValue());
                xr.createCell(6).setCellValue(str(row.get("unit")));
                xr.createCell(7).setCellValue(((Number) row.getOrDefault("box_size", 1)).intValue());
            }
            java.io.ByteArrayOutputStream bos = new java.io.ByteArrayOutputStream();
            wb.write(bos);
            return ResponseEntity.ok()
                    .header(org.springframework.http.HttpHeaders.CONTENT_DISPOSITION,
                            "attachment; filename=products.xlsx")
                    .contentType(org.springframework.http.MediaType
                            .APPLICATION_OCTET_STREAM)
                    .body(bos.toByteArray());
        }
    }

    public record XlsxImportReq(java.util.List<List<String>> rows) {}

    /** 商品 XLSX 导入：前端用 SheetJS 读成二维数组提交（跳过表头、重复 sku 幂等）。 */
    @PostMapping("/import/products.xlsx")
    public Result<Map<String, Object>> importProductsXlsx(@RequestBody XlsxImportReq req) {
        var user = AuthContext.require(Role.OPERATOR);
        if (req.rows() == null || req.rows().isEmpty()) {
            throw BizException.badRequest("表格内容为空");
        }
        int inserted = 0;
        int skipped = 0;
        int bad = 0;
        boolean header = true;
        for (List<String> row : req.rows()) {
            if (row == null || row.isEmpty()) {
                continue;
            }
            if (header) {
                header = false;
                if (row.get(0) != null && row.get(0).toLowerCase().contains("sku")) {
                    continue; // 表头行
                }
            }
            if (row.size() < 6 || row.get(0) == null || row.get(0).isBlank()) {
                bad++;
                continue;
            }
            String sku = row.get(0).trim();
            Integer dup = product.countBySku(sku);
            if (dup != null && dup > 0) {
                skipped++;
                continue;
            }
            try {
                product.insertProduct(sku, row.get(1).trim(), row.get(2).trim(),
                        new BigDecimal(row.get(3).trim()), new BigDecimal(row.get(4).trim()),
                        Integer.parseInt(row.get(5).trim()));
                inserted++;
            } catch (RuntimeException e) {
                bad++;
            }
        }
        audit.write(user.username(), "IMPORT_PRODUCTS_XLSX", "product", null, null,
                "inserted=" + inserted + " skipped=" + skipped + " bad=" + bad);
        return Result.ok(Map.of("inserted", inserted, "skipped", skipped, "bad", bad));
    }

    private static String str(Object o) {
        return o == null ? "" : String.valueOf(o);
    }

    private static String csv(Object o) {
        String s = o == null ? "" : String.valueOf(o);
        if (s.contains(",") || s.contains("\"") || s.contains("\n")) {
            return "\"" + s.replace("\"", "\"\"") + "\"";
        }
        return s;
    }
}
