package com.jxc.feed;

import com.jxc.auth.AuthContext;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 功能：关注供应商 + 到货 Feed 收件箱（黑马 关注/Set + Feed/ZSet 同构移植）
 * 数据流向：POST follow → SADD follows:{user} 供应商id
 *          采购 RECEIVED → 查该供应商粉丝 → ZADD feed:{user} score=now member=事件JSON
 *          GET /api/feed?before_score=&limit= → ZREVRANGEBYSCORE 滚动分页（黑马同构）
 * 数据形状：follows:{user} = Set{supplierId...}；feed:{user} = {eventJson: score=时间戳}
 * 面试要点：Set 做关注关系（交并差可扩展「共同关注」）；ZSet score=时间戳做收件箱滚动。
 */
@Service
public class FeedService {
    private static final Logger log = LoggerFactory.getLogger(FeedService.class);

    private final StringRedisTemplate redis;

    public FeedService(StringRedisTemplate redis) {
        this.redis = redis;
    }

    private String followsKey() {
        var user = AuthContext.requireLogin();
        return "follows:" + user.username();
    }

    /** 关注/取关切换；@return true=已关注 */
    public boolean toggleFollow(long supplierId, boolean follow) {
        String key = followsKey();
        if (follow) {
            redis.opsForSet().add(key, String.valueOf(supplierId));
            return true;
        }
        redis.opsForSet().remove(key, String.valueOf(supplierId));
        return false;
    }

    public boolean isFollowing(long supplierId) {
        Boolean b = redis.opsForSet().isMember(followsKey(), String.valueOf(supplierId));
        return Boolean.TRUE.equals(b);
    }

    public Set<String> myFollows() {
        Set<String> s = redis.opsForSet().members(followsKey());
        return s == null ? Set.of() : s;
    }

    /** 采购入库触发：给该供应商的每个粉丝收件箱塞一条到货事件。 */
    public void publishArrival(String supplierName, String poNo, long supplierId) {
        try {
            // 反查：谁关注了这个 supplierId（扫 follows:* 太贵——demo 用正向：粉丝列表在 Set 里，
            // 这里改从 supplierId 反查需要维护反向索引；简化：扫本实例已知关注者通过 DB 不可行。
            // 采用黑马方案：事件广播到「关注了该供应商的用户」——维护 reverse 关注集合。
            Set<String> followers = redis.opsForSet().members("followers:" + supplierId);
            if (followers == null || followers.isEmpty()) {
                return;
            }
            String event = String.format(
                    "{\"type\":\"ARRIVAL\",\"supplier\":\"%s\",\"po_no\":\"%s\",\"ts\":%d}",
                    supplierName, poNo, System.currentTimeMillis());
            long score = System.currentTimeMillis();
            for (String u : followers) {
                redis.opsForZSet().add("feed:" + u, event, score);
                // 收件箱只留最近 200 条（裁剪）
                redis.opsForZSet().removeRange("feed:" + u, 0, -201);
            }
            log.info("feed arrival supplier={} po={} followers={}", supplierName, poNo, followers.size());
        } catch (Exception e) {
            log.warn("publishArrival fail: {}", e.getMessage());
        }
    }

    /** 关注时同步维护反向索引 followers:{supplierId}。 */
    public void syncReverse(long supplierId, String username, boolean follow) {
        try {
            if (follow) {
                redis.opsForSet().add("followers:" + supplierId, username);
            } else {
                redis.opsForSet().remove("followers:" + supplierId, username);
            }
        } catch (Exception e) {
            log.debug("reverse sync fail: {}", e.getMessage());
        }
    }

    /**
     * 我的到货动态（滚动分页）：before_score=上次最后一条的 score（exclusive）。
     * 首页不传 before → 取最新 limit 条。
     */
    public List<Map<String, Object>> myFeed(Long beforeScore, int limit) {
        var user = AuthContext.requireLogin();
        String key = "feed:" + user.username();
        Set<String> events;
        if (beforeScore == null) {
            events = redis.opsForZSet().reverseRange(key, 0, limit - 1);
        } else {
            events = redis.opsForZSet().reverseRangeByScore(
                    key, beforeScore.doubleValue(), Double.NEGATIVE_INFINITY, 0, limit);
        }
        List<Map<String, Object>> out = new ArrayList<>();
        if (events == null) {
            return out;
        }
        for (String e : events) {
            Double sc = redis.opsForZSet().score(key, e);
            out.add(Map.of("event", e, "score", sc == null ? 0L : sc.longValue()));
        }
        return out;
    }
}
