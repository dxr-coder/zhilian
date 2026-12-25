package com.jxc.product;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.BizException;
import com.jxc.mapper.ProductMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 功能：商品主数据 CRUD（传统 Java 业务）。
 * 数据流向：列表/新建/改价/停用 → product 表 + audit_log
 * 数据形状：product {id,sku,name,category,unit_price,cost_price,safety_qty,enabled}
 */
@Service
public class ProductService {
    private final ProductMapper product;
    private final AuditService audit;

    public ProductService(ProductMapper product, AuditService audit) {
        this.product = product;
        this.audit = audit;
    }

    public List<Map<String, Object>> list() {
        AuthContext.requireLogin();
        return product.selectList();
    }

    public Map<String, Object> get(long id) {
        AuthContext.requireLogin();
        List<Map<String, Object>> rows = product.selectById(id);
        if (rows.isEmpty()) {
            throw BizException.notFound("商品不存在: " + id);
        }
        return rows.get(0);
    }

    @Transactional
    public Map<String, Object> create(String sku, String name, String category,
                                      BigDecimal unitPrice, BigDecimal costPrice, Integer safetyQty) {
        var user = AuthContext.require(Role.OPERATOR);
        if (sku == null || sku.isBlank()) {
            throw BizException.badRequest("商品编码 SKU 不能为空");
        }
        if (name == null || name.isBlank()) {
            throw BizException.badRequest("名称不能为空");
        }
        Integer exists = product.countBySku(sku.trim());
        if (exists != null && exists > 0) {
            throw BizException.conflict("SKU 已存在: " + sku);
        }
        product.insertProduct(sku.trim(), name.trim(),
                category == null || category.isBlank() ? "厨房电器" : category,
                unitPrice == null ? BigDecimal.ZERO : unitPrice,
                costPrice == null ? BigDecimal.ZERO : costPrice,
                safetyQty == null ? 0 : safetyQty);
        Long id = product.selectIdBySku(sku.trim());
        product.insertStockIfAbsent(id);
        audit.write(user.username(), "PRODUCT_CREATE", "product", String.valueOf(id),
                null, sku + " " + name);
        return get(id);
    }

    @Transactional
    public Map<String, Object> update(long id, String name, String category,
                                      BigDecimal unitPrice, BigDecimal costPrice,
                                      Integer safetyQty, Integer enabled) {
        var user = AuthContext.require(Role.OPERATOR);
        Map<String, Object> before = get(id);
        // COALESCE 语义与原「null 则用旧值」等价——null 参数在 XML 里落到 COALESCE 回退列
        product.updateProduct(id,
                name != null && !name.isBlank() ? name : null,
                category != null && !category.isBlank() ? category : null,
                unitPrice, costPrice, safetyQty, enabled);
        audit.write(user.username(), "PRODUCT_UPDATE", "product", String.valueOf(id),
                String.valueOf(before.get("name")), String.valueOf(name));
        return get(id);
    }
}
