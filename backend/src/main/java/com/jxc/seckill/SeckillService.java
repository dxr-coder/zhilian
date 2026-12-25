package com.jxc.seckill;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.BizException;
import com.jxc.hot.HotService;
import com.jxc.mapper.MarketingMapper;
import com.jxc.stock.StockService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.io.ClassPathResource;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import jakarta.annotation.PostConstruct;
import java.math.BigDecimal;
import java.sql.Timestamp;
import java.time.Duration;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ThreadLocalRandom;

/**
 * 功能：限时秒杀（黑马点评同构移植）——Lua 原子抢资格 + Stream 异步落库 + 独立特价单
 * 数据流向：POST /{id}/grab → seckill.lua（查号牌→查重复→扣号牌→记名单→XADD）
 *          → 返回 0/1/2 → 0 时 SeckillConsumer 消费 stream.seckill → seckill_order + 扣主库存
 * 数据形状：activity {id, title, orig_price, seckill_price, live_stock, start_at, end_at}
 *          grab 结果 {code:0, order_no} / {code:1 号牌不足} / {code:2 重复抢购}
 * 面试要点：Redis 只发资格（快、原子），DB 才落账（稳）；Stream 削峰 + pending 兜底。
 */
@Service
public class SeckillService {
    private static final Logger log = LoggerFactory.getLogger(SeckillService.class);
    static final String STREAM_KEY = "stream.seckill";
    private static final DateTimeFormatter NO_FMT = DateTimeFormatter.ofPattern("yyyyMMddHHmmss");

    private final StringRedisTemplate redis;
    private final MarketingMapper marketing;
    private final AuditService audit;
    private final StockService stock;
    private final HotService hot;
    private DefaultRedisScript<Long> grabScript;

    public SeckillService(StringRedisTemplate redis, MarketingMapper marketing,
                          AuditService audit, StockService stock, HotService hot) {
        this.redis = redis;
        this.marketing = marketing;
        this.audit = audit;
        this.stock = stock;
        this.hot = hot;
    }

    @PostConstruct
    void loadScript() {
        grabScript = new DefaultRedisScript<>();
        grabScript.setLocation(new ClassPathResource("seckill.lua"));
        grabScript.setResultType(Long.class);
    }

    /** 活动列表 + 实时号牌数（Redis GET，缺失降级 DB stock）。 */
    public List<Map<String, Object>> list() {
        List<Map<String, Object>> rows = marketing.selectSeckillList();
        for (Map<String, Object> r : rows) {
            long id = ((Number) r.get("id")).longValue();
            String live = redis.opsForValue().get(stockKey(id));
            r.put("live_stock", live == null ? r.get("stock") : Integer.parseInt(live));
            r.put("in_window", inWindow(r));
        }
        return rows;
    }

    public static LocalDateTime toLdt(Object v) {
        if (v instanceof Timestamp ts) {
            return ts.toLocalDateTime();
        }
        String s = String.valueOf(v);
        try {
            return LocalDateTime.parse(s.substring(0, Math.min(19, s.length())),
                    DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss"));
        } catch (Exception e) {
            return LocalDateTime.parse(s);
        }
    }

    private boolean inWindow(Map<String, Object> r) {
        try {
            LocalDateTime start = toLdt(r.get("start_at"));
            LocalDateTime end = toLdt(r.get("end_at"));
            LocalDateTime now = LocalDateTime.now();
            return "ACTIVE".equals(r.get("status"))
                    && !now.isBefore(start) && !now.isAfter(end);
        } catch (Exception e) {
            return false;
        }
    }

    public String stockKey(long actId) {
        return "seckill:stock:" + actId;
    }

    public String buyerKey(long actId) {
        return "seckill:buyer:" + actId;
    }

    /** 预热号牌：SET 号牌（TTL 到活动结束）+ 清空买家名单。 */
    public void warmup(long actId, int dbStock, LocalDateTime endAt) {
        long ttlSec = Duration.between(LocalDateTime.now(), endAt).getSeconds();
        if (ttlSec <= 0) {
            return;
        }
        redis.opsForValue().set(stockKey(actId), String.valueOf(dbStock),
                Duration.ofSeconds(ttlSec));
        redis.delete(buyerKey(actId));
    }

    /**
     * 抢资格（Lua 原子五步）。
     * @return code 0=抢到（带单号） / 1=号牌不足 / 2=重复抢购
     */
    public Map<String, Object> grab(long actId, String buyer) {
        var user = AuthContext.require(Role.OPERATOR);
        // MyBatis：活动不存在返回 null（原 queryForMap 抛异常）
        Map<String, Object> act = marketing.selectSeckillById(actId);
        if (act == null) {
            throw BizException.notFound("秒杀活动不存在: " + actId);
        }
        if (!inWindow(act)) {
            throw BizException.conflict("秒杀未开始或已结束");
        }
        if (!Boolean.TRUE.equals(redis.hasKey(stockKey(actId)))) {
            warmup(actId, ((Number) act.get("stock")).intValue(), toLdt(act.get("end_at")));
        }
        String orderNo = "SK" + LocalDateTime.now().format(NO_FMT)
                + String.format("%03d", ThreadLocalRandom.current().nextInt(1000));
        Long code = redis.execute(grabScript,
                List.of(stockKey(actId), buyerKey(actId)),
                buyer);
        long c = code == null ? 1 : code;
        if (c == 0) {
            // Lua 禁 XADD（非确定性命令）→ 资格到手后 Java 单独入队（黑马同构）
            var fields = new java.util.HashMap<String, String>();
            fields.put("activity_id", String.valueOf(actId));
            fields.put("buyer", buyer);
            fields.put("order_no", orderNo);
            fields.put("unit_price", String.valueOf(act.get("seckill_price")));
            redis.opsForStream().add(STREAM_KEY, fields);
        }
        audit.write(user.username(), "SECKILL_GRAB", "seckill_activity",
                String.valueOf(actId), null, "buyer=" + buyer + " code=" + c);
        if (c == 0) {
            return Map.of("code", 0, "order_no", orderNo);
        }
        if (c == 1) {
            return Map.of("code", 1, "msg", "手慢了，号牌已抢完");
        }
        return Map.of("code", 2, "msg", "你已抢过，勿重复下单");
    }

    /**
     * Stream 消费落库（SeckillConsumer 调用，事务内）：
     * 插入 seckill_order + 扣主库存（version 乐观锁重试3次）。
     * 库存不足/重试耗尽 → 订单记 FAILED 留痕，不抛异常（消费侧据此 XACK）。
     */
    @Transactional
    public void fulfill(String orderNo, long actId, String buyer,
                        String unitPrice, long productId, int qty) {
        Integer exists = marketing.countSeckillOrder(orderNo);
        if (exists != null && exists > 0) {
            return; // 幂等：重复消息直接跳过
        }
        marketing.insertSeckillOrder(orderNo, actId, productId, qty,
                new BigDecimal(unitPrice), buyer);
        for (int i = 0; i < 3; i++) {
            Map<String, Object> st = stock.get(productId, "MAIN");
            long version = ((Number) st.get("version")).longValue();
            int have = ((Number) st.get("qty")).intValue();
            if (have < qty) {
                marketing.markSeckillFailed(orderNo);
                audit.write("system", "SECKILL_FAILED", "seckill_order", orderNo,
                        "insufficient stock", "buyer=" + buyer);
                return;
            }
            if (stock.deductWithVersion(productId, "MAIN", qty, version, "SECKILL", orderNo)) {
                audit.write("system", "SECKILL_FULFILLED", "seckill_order", orderNo,
                        null, "buyer=" + buyer + " price=" + unitPrice);
                hot.onSale(productId, qty);  // 秒杀出库同样上榜
                return;
            }
        }
        marketing.markSeckillFailed(orderNo);
        audit.write("system", "SECKILL_FAILED", "seckill_order", orderNo,
                "version conflict x3", "buyer=" + buyer);
    }

    /** 供 Consumer 解析消息里的商品/价格（按活动查）。 */
    public Map<String, Object> activityProduct(long actId) {
        // MyBatis：不存在返回 null（原 queryForMap 抛异常）
        Map<String, Object> r = marketing.selectSeckillProduct(actId);
        if (r == null) {
            throw BizException.notFound("秒杀活动不存在: " + actId);
        }
        return r;
    }
}
