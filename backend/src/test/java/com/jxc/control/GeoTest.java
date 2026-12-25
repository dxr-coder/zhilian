package com.jxc.control;

import com.jxc.JxcApplication;
import com.jxc.api.GeoController;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.auth.UserSession;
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
 * 功能：黑马移植②GEO 就近门店/仓
 * 数据流向：GEOADD geo:store(仅LINE) → GEORADIUS 按距离升序；Redis 挂降级 Haversine
 * 前置：Redis ≥3.2（GEO）本机运行。
 */
@SpringBootTest(classes = JxcApplication.class)
@ActiveProfiles("test")
class GeoTest {

    @Autowired
    private GeoController geo;

    @BeforeEach
    void login() {
        AuthContext.set(new UserSession("tester", Role.OPERATOR));
    }

    @AfterEach
    void logout() {
        AuthContext.clear();
    }

    @Test
    void nearbyStores_sortedByDistance_onlyLine() {
        // 中心点放杭州（MAIN坐标）：苏宁杭州店最近；京东/天猫是 ONLINE 不该出现
        List<Map<String, Object>> stores = geo.nearbyStores(120.1551, 30.2741, 50).data();
        assertFalse(stores.isEmpty(), "附近应有线下门店");
        assertEquals("SN-HD", stores.get(0).get("code"), "杭州店应最近");
        for (Map<String, Object> s : stores) {
            assertNotEquals("JD-BJ", s.get("code"), "线上仓不参与附近");
            assertNotEquals("TM-SH", s.get("code"), "线上仓不参与附近");
        }
        // 距离升序
        for (int i = 1; i < stores.size(); i++) {
            double prev = ((Number) stores.get(i - 1).get("distance_km")).doubleValue();
            double cur = ((Number) stores.get(i).get("distance_km")).doubleValue();
            assertTrue(prev <= cur, "必须按距离升序");
        }
    }

    @Test
    void nearestWarehouses_fromHangzhou() {
        List<Map<String, Object>> whs = geo.nearestWarehouses(120.1551, 30.2741, 500).data();
        assertFalse(whs.isEmpty(), "应有仓库");
        assertEquals("MAIN", whs.get(0).get("code"), "中心仓(杭州)应最近");
    }

    @Test
    void haversine_math() {
        // 杭州→上海 约 165km 容差
        double d = GeoController.haversine(30.2741, 120.1551, 31.2304, 121.4737);
        assertTrue(d > 140 && d < 200, "杭州-上海距离约165km，实际=" + d);
    }
}
