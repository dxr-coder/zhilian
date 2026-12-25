package com.jxc.api;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.Result;
import com.jxc.mapper.MarketingMapper;
import com.jxc.seckill.SeckillService;
import org.springframework.web.bind.annotation.*;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 功能：限时秒杀接口——活动列表 / 抢购 / 建活动
 * 数据流向：GET /api/seckill → 活动+Redis实时号牌；POST /{id}/grab → Lua 抢资格
 *          POST /api/seckill → 建活动并预热号牌
 * 数据形状：activity {id,title,seckill_price,live_stock,in_window}
 *          grab → {code:0,order_no} / {code:1,msg} / {code:2,msg}
 */
@RestController
@RequestMapping("/api/seckill")
public class SeckillController {
    private final SeckillService seckill;
    private final MarketingMapper marketing;
    private final AuditService audit;

    public SeckillController(SeckillService seckill, MarketingMapper marketing, AuditService audit) {
        this.seckill = seckill;
        this.marketing = marketing;
        this.audit = audit;
    }

    @GetMapping
    public Result<List<Map<String, Object>>> list() {
        AuthContext.requireLogin();
        return Result.ok(seckill.list());
    }

    /** 抢购：0 成功返回单号；1/2 → 409 业务冲突。 */
    @PostMapping("/{id}/grab")
    public Result<Map<String, Object>> grab(@PathVariable long id) {
        var user = AuthContext.require(Role.OPERATOR);
        Map<String, Object> r = seckill.grab(id, user.username());
        int code = ((Number) r.get("code")).intValue();
        if (code != 0) {
            return Result.fail(409, String.valueOf(r.get("msg")));
        }
        return Result.ok(r);
    }

    /** 创建秒杀活动（OPERATOR+）：body{product_id, seckill_price, stock, start_at, end_at} */
    @PostMapping
    public Result<Map<String, Object>> create(@RequestBody Map<String, Object> body) {
        var user = AuthContext.require(Role.OPERATOR);
        long productId = Long.parseLong(String.valueOf(body.get("product_id")));
        BigDecimal seckillPrice = new BigDecimal(String.valueOf(body.get("seckill_price")));
        int stockQty = Integer.parseInt(String.valueOf(body.getOrDefault("stock", 10)));
        String startAt = String.valueOf(body.get("start_at"));
        String endAt = String.valueOf(body.get("end_at"));
        // MyBatis：商品不存在返回 null（原 queryForMap 抛异常）
        Map<String, Object> prod = marketing.selectProductForSeckill(productId);
        if (prod == null) {
            return Result.fail(404, "商品不存在: " + productId);
        }
        marketing.insertSeckillActivity(productId, "限时抢购·" + prod.get("name"),
                (BigDecimal) prod.get("unit_price"), seckillPrice, stockQty, startAt, endAt);
        Long actId = marketing.selectMaxSeckillId();
        // 预热号牌（TTL 到活动结束）
        seckill.warmup(actId, stockQty,
                SeckillService.toLdt(endAt));
        audit.write(user.username(), "SECKILL_CREATE", "seckill_activity",
                String.valueOf(actId), null, "price=" + seckillPrice + " stock=" + stockQty);
        return Result.ok(Map.of("id", actId, "status", "ACTIVE"));
    }
}
