package com.jxc.api;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.common.BizException;
import com.jxc.common.Result;
import com.jxc.mapper.MarketingMapper;
import org.springframework.web.bind.annotation.*;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * 功能：分级价报价 + 促销满减赠品（批次⑦）。
 * 数据流向：POST /api/quote → product 价 → price_rule 等级价 → promo 生效计算
 *          GET /api/promo → 促销列表
 * 数据形状：quote {sku, customer_level:'GOLD', unit_price:255, total:2550,
 *                 promos:[{name, off:300}], final_amt:2250}
 */
@RestController
@RequestMapping("/api")
public class PromoController {
    private final MarketingMapper marketing;
    private final AuditService audit;

    public PromoController(MarketingMapper marketing, AuditService audit) {
        this.marketing = marketing;
        this.audit = audit;
    }

    /** 智能报价：等级价（起批量）+ 生效中的满减/赠品 → 最终价（GET：S2S 只读令牌可用）。 */
    @GetMapping("/quote")
    public Result<Map<String, Object>> quote(@RequestParam String sku,
                                             @RequestParam(required = false) String customer_level,
                                             @RequestParam(defaultValue = "1") int qty) {
        var user = AuthContext.requireLogin();
        if (sku == null || sku.isBlank() || qty <= 0) {
            throw BizException.badRequest("sku 必填、qty > 0");
        }
        String level = customer_level == null || customer_level.isBlank()
                ? "NORMAL" : customer_level.trim().toUpperCase();
        List<Map<String, Object>> prod = marketing.selectProductBySku(sku);
        if (prod.isEmpty()) {
            throw BizException.notFound("商品不存在: " + sku);
        }
        long pid = ((Number) prod.get(0).get("id")).longValue();
        BigDecimal listPrice = (BigDecimal) prod.get(0).get("unit_price");

        // 等级价：同等级满足起批量的最优价（起批量大的优先，更接近真实批发规则）
        List<Map<String, Object>> rules = marketing.selectPriceRules(pid, level, qty);
        BigDecimal unit = rules.isEmpty() ? listPrice : (BigDecimal) rules.get(0).get("price");
        BigDecimal gross = unit.multiply(BigDecimal.valueOf(qty));

        // 生效促销（今天在期内且 ACTIVE）
        List<Map<String, Object>> promos = marketing.selectPromosWithGift();
        List<Map<String, Object>> applied = new ArrayList<>();
        BigDecimal offTotal = BigDecimal.ZERO;
        for (Map<String, Object> p : promos) {
            BigDecimal th = (BigDecimal) p.get("threshold_amt");
            if (gross.compareTo(th) < 0) {
                continue;
            }
            if ("REDUCE".equals(String.valueOf(p.get("promo_type")))) {
                BigDecimal off = (BigDecimal) p.get("off_amt");
                offTotal = offTotal.add(off);
                applied.add(Map.of("name", p.get("name"), "type", "REDUCE",
                        "off", off));
            } else {
                var gift = new java.util.LinkedHashMap<String, Object>();
                gift.put("name", p.get("name"));
                gift.put("type", "GIFT");
                gift.put("gift", p.get("gift_note"));
                if (p.get("gift_sku") != null) {
                    gift.put("gift_sku", p.get("gift_sku"));
                    gift.put("gift_name", p.get("gift_name"));
                    gift.put("gift_qty", p.getOrDefault("gift_qty", 1));
                    gift.put("gift_real", true);  // 真联动：出库时扣赠品库存
                }
                applied.add(gift);
            }
        }
        BigDecimal finalAmt = gross.subtract(offTotal).max(BigDecimal.ZERO)
                .setScale(2, RoundingMode.HALF_UP);
        audit.write(user.username(), "QUOTE", "product", sku, null,
                "level=" + level + " qty=" + qty + " final=" + finalAmt);
        return Result.ok(Map.of(
                "sku", sku,
                "product_name", prod.get(0).get("name"),
                "customer_level", level,
                "list_price", listPrice,
                "unit_price", unit,
                "qty", qty,
                "gross", gross,
                "promos", applied,
                "discount_total", offTotal,
                "final_amt", finalAmt));
    }

    /** 促销列表。 */
    @GetMapping("/promo")
    public Result<List<Map<String, Object>>> promos() {
        AuthContext.requireLogin();
        return Result.ok(marketing.selectPromoList());
    }

    /** 等级价列表（某 SKU）。 */
    @GetMapping("/price-rule")
    public Result<List<Map<String, Object>>> priceRules(@RequestParam(required = false) String sku) {
        AuthContext.requireLogin();
        String like = (sku == null || sku.isBlank()) ? "%" : "%" + sku.trim() + "%";
        return Result.ok(marketing.selectPriceRuleList(like));
    }
}
