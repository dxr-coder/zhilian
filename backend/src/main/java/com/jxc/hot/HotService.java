package com.jxc.hot;

import com.jxc.mapper.MarketingMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 功能：销量热度榜（黑马 ZSet 同构移植）——每笔出库 ZINCRBY 上榜，TopN 驱动补货与陈列
 * 数据流向：SaleService SHIPPED / Seckill fulfill → ZINCRBY hot:products qty member=productId
 *          GET top → ZREVRANGE WITHSCORES → join 商品名
 * 数据形状：hot:products = {productId: 累计销量}；top item {product_id, name, hot_score}
 * 面试要点：ZSet 天然有序（score=销量），读榜 O(logN+M)；Redis 挂降级 SQL 汇总。
 */
@Service
public class HotService {
    private static final Logger log = LoggerFactory.getLogger(HotService.class);
    static final String KEY = "hot:products";

    private final StringRedisTemplate redis;
    private final MarketingMapper marketing;

    public HotService(StringRedisTemplate redis, MarketingMapper marketing) {
        this.redis = redis;
        this.marketing = marketing;
    }

    /** 出库事件上榜（qty 为本次销量；失败不阻断主流程）。 */
    public void onSale(long productId, int qty) {
        try {
            redis.opsForZSet().incrementScore(KEY, String.valueOf(productId), qty);
        } catch (Exception e) {
            log.debug("hot incr fail: {}", e.getMessage());
        }
    }

    /** 热销 TopN（score 降序）；Redis 无数据 → 降级按流水汇总。 */
    public List<Map<String, Object>> top(int n) {
        try {
            Set<String> ids = redis.opsForZSet().reverseRange(KEY, 0, n - 1);
            if (ids == null || ids.isEmpty()) {
                return fallbackTop(n);
            }
            List<Map<String, Object>> out = new ArrayList<>();
            for (String id : ids) {
                Double score = redis.opsForZSet().score(KEY, id);
                List<Map<String, Object>> rows = marketing.selectProductBrief(Long.parseLong(id));
                if (rows.isEmpty()) {
                    continue;
                }
                Map<String, Object> row = rows.get(0);
                row.put("hot_score", score == null ? 0 : score.longValue());
                out.add(row);
            }
            return out;
        } catch (Exception e) {
            log.warn("hot top fail, fallback SQL: {}", e.getMessage());
            return fallbackTop(n);
        }
    }

    /** Redis 挂/未热身时的降级：按近30天出库流水汇总。 */
    private List<Map<String, Object>> fallbackTop(int n) {
        return marketing.hotFallbackTop(n);
    }
}
