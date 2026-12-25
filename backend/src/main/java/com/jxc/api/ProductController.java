package com.jxc.api;

import com.jxc.product.ProductService;
import com.jxc.common.Result;
import org.springframework.web.bind.annotation.*;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 功能：商品 CRUD 接口（传统 Java 业务）。
 * 数据流向：GET/POST/PUT /api/product → ProductService → product 表
 */
@RestController
@RequestMapping("/api/product")
public class ProductController {
    private final ProductService products;

    public ProductController(ProductService products) {
        this.products = products;
    }

    @GetMapping
    public Result<List<Map<String, Object>>> list() {
        return Result.ok(products.list());
    }

    @GetMapping("/{id}")
    public Result<Map<String, Object>> get(@PathVariable long id) {
        return Result.ok(products.get(id));
    }

    public record CreateReq(String sku, String name, String category,
                            BigDecimal unitPrice, BigDecimal costPrice, Integer safetyQty) {}

    @PostMapping
    public Result<Map<String, Object>> create(@RequestBody CreateReq req) {
        return Result.ok(products.create(
                req.sku(), req.name(), req.category(),
                req.unitPrice(), req.costPrice(), req.safetyQty()));
    }

    public record UpdateReq(String name, String category, BigDecimal unitPrice,
                            BigDecimal costPrice, Integer safetyQty, Integer enabled) {}

    @PutMapping("/{id}")
    public Result<Map<String, Object>> update(@PathVariable long id, @RequestBody UpdateReq req) {
        return Result.ok(products.update(
                id, req.name(), req.category(),
                req.unitPrice(), req.costPrice(), req.safetyQty(), req.enabled()));
    }
}
