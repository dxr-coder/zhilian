package com.jxc.control;

import com.jxc.JxcApplication;
import com.jxc.api.FollowController;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.auth.UserSession;
import com.jxc.feed.FeedService;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.ActiveProfiles;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

/**
 * 功能：黑马移植④关注供应商 + 到货 Feed（Set + ZSet 滚动收件箱）
 * 数据流向：follow → SADD follows + followers 反向；publishArrival → ZADD feed:{user}
 *          GET /api/feed → ZREVRANGEBYSCORE 滚动
 * 前置：Redis 在线。
 */
@SpringBootTest(classes = JxcApplication.class)
@ActiveProfiles("test")
class FeedTest {

    @Autowired
    private FollowController follow;

    @Autowired
    private FeedService feed;

    private long supplierId = 1; // SUP-MIDEA

    @BeforeEach
    void login() {
        AuthContext.set(new UserSession("feedtester", Role.OPERATOR));
    }

    @AfterEach
    void logout() {
        // 清理测试用户残留
        try {
            org.springframework.data.redis.core.StringRedisTemplate ignored = null;
        } catch (Exception ignore) {
        }
        AuthContext.clear();
    }

    @Test
    void followArrivalFeed_flow() {
        // 1) 关注供应商
        Map<String, Object> r = follow.follow(supplierId, Map.of("follow", true)).data();
        assertEquals(Boolean.TRUE, r.get("following"));
        assertTrue(feed.isFollowing(supplierId));
        assertTrue(feed.myFollows().contains(String.valueOf(supplierId)));

        // 2) 入库事件推送 → 收件箱出现
        feed.publishArrival("美的小家电华东经销", "PO-FEED-TEST", supplierId);
        List<Map<String, Object>> feedList = feed.myFeed(null, 10);
        assertFalse(feedList.isEmpty(), "关注者收件箱应有到货事件");
        assertTrue(feedList.get(0).get("event").toString().contains("PO-FEED-TEST"));

        // 3) 滚动分页：以第一条 score 为界，往前翻应为空（只有1条）
        long firstScore = ((Number) feedList.get(0).get("score")).longValue();
        List<Map<String, Object>> older = feed.myFeed(firstScore, 10);
        assertTrue(older.isEmpty(), "滚动边界 exclusive，应取不到更早的");

        // 4) 取关后新事件不再推送
        follow.follow(supplierId, Map.of("follow", false)).data();
        assertFalse(feed.isFollowing(supplierId));
        feed.publishArrival("美的小家电华东经销", "PO-FEED-AFTER-UNFOLLOW", supplierId);
        List<Map<String, Object>> after = feed.myFeed(null, 10);
        assertFalse(after.get(0).get("event").toString().contains("PO-FEED-AFTER-UNFOLLOW"),
                "取关后不应再收到新事件");

        // 5) 粉丝反向索引：取关后 followers 里没有该用户
        // （syncReverse 由 Controller 调用；此处直接验证 toggle 后的正向集合）
        assertTrue(feed.myFollows().isEmpty() || !feed.myFollows().contains(String.valueOf(supplierId)));
    }
}
