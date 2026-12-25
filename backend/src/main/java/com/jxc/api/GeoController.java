package com.jxc.api;

import com.jxc.auth.AuthContext;
import com.jxc.common.Result;
import com.jxc.mapper.StoreMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.data.geo.Circle;
import org.springframework.data.geo.Distance;
import org.springframework.data.geo.GeoResult;
import org.springframework.data.geo.GeoResults;
import org.springframework.data.geo.Metrics;
import org.springframework.data.geo.Point;
import org.springframework.data.redis.connection.RedisGeoCommands;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.web.bind.annotation.*;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * 功能：GEO 就近门店/仓（黑马 GEO 同构移植）
 * 数据流向：启动/查询时 GEOADD geo:store(仅线下) / geo:warehouse → GEORADIUS 半径排序
 *          Redis 不可用 → 降级 SQL Haversine 距离计算（业务不挂）
 * 数据形状：nearby {code, name, distance_km} 按距离升序
 * 面试要点：GEO 底层是 ZSet(geohash)；线上仓不参与「附近」（业务合理性）；
 *          调拨场景按距离推荐最近有货仓。
 */
@RestController
@RequestMapping("/api/geo")
public class GeoController {
    private static final Logger log = LoggerFactory.getLogger(GeoController.class);
    private static final String KEY_STORE = "geo:store";
    private static final String KEY_WH = "geo:warehouse";

    private final StringRedisTemplate redis;
    private final StoreMapper store;

    public GeoController(StringRedisTemplate redis, StoreMapper store) {
        this.redis = redis;
        this.store = store;
    }

    /** 附近线下门店（默认半径5km；ONLINE 仓不进 GEO）。 */
    @GetMapping("/stores")
    public Result<List<Map<String, Object>>> nearbyStores(
            @RequestParam(defaultValue = "120.1551") double x,
            @RequestParam(defaultValue = "30.2741") double y,
            @RequestParam(defaultValue = "5") double radiusKm) {
        AuthContext.requireLogin();
        refreshStores();
        try {
            Circle circle = new Circle(new Point(x, y), new Distance(radiusKm, Metrics.KILOMETERS));
            GeoResults<RedisGeoCommands.GeoLocation<String>> results = redis.opsForGeo().radius(
                    KEY_STORE, circle,
                    RedisGeoCommands.GeoRadiusCommandArgs.newGeoRadiusArgs()
                            .sortAscending().limit(20).includeDistance());
            List<Map<String, Object>> out = new ArrayList<>();
            if (results != null) {
                for (GeoResult<RedisGeoCommands.GeoLocation<String>> r : results) {
                    // MyBatis：不存在返回 null（原 queryForMap 抛异常）
                    Map<String, Object> row = store.selectStoreByCode(r.getContent().getName());
                    if (row == null) {
                        continue;
                    }
                    row.put("distance_km",
                            r.getDistance() == null ? 0 : Math.round(r.getDistance().getNormalizedValue() * 100) / 100.0);
                    out.add(row);
                }
            }
            return Result.ok(out);
        } catch (Exception e) {
            log.warn("GEO 查询失败，降级 Haversine: {}", e.getMessage());
            return Result.ok(haversineStores(x, y, radiusKm));
        }
    }

    /** 就近仓推荐（调拨场景：缺货时按距离推最近仓）。 */
    @GetMapping("/warehouses")
    public Result<List<Map<String, Object>>> nearestWarehouses(
            @RequestParam(defaultValue = "120.1551") double x,
            @RequestParam(defaultValue = "30.2741") double y,
            @RequestParam(defaultValue = "50") double radiusKm) {
        AuthContext.requireLogin();
        refreshWarehouses();
        try {
            Circle circle = new Circle(new Point(x, y), new Distance(radiusKm, Metrics.KILOMETERS));
            GeoResults<RedisGeoCommands.GeoLocation<String>> results = redis.opsForGeo().radius(
                    KEY_WH, circle,
                    RedisGeoCommands.GeoRadiusCommandArgs.newGeoRadiusArgs()
                            .sortAscending().limit(10).includeDistance());
            List<Map<String, Object>> out = new ArrayList<>();
            if (results != null) {
                for (GeoResult<RedisGeoCommands.GeoLocation<String>> r : results) {
                    Map<String, Object> row = store.selectWarehouseByCode(r.getContent().getName());
                    if (row == null) {
                        continue;
                    }
                    row.put("distance_km",
                            r.getDistance() == null ? 0 : Math.round(r.getDistance().getNormalizedValue() * 100) / 100.0);
                    out.add(row);
                }
            }
            return Result.ok(out);
        } catch (Exception e) {
            log.warn("GEO 仓查询失败，降级 Haversine: {}", e.getMessage());
            return Result.ok(haversineWarehouses(x, y, radiusKm));
        }
    }

    /** 懒同步：DB 有坐标而 GEO 没有 → GEOADD（增量，幂等）。 */
    private void refreshStores() {
        try {
            List<Map<String, Object>> rows = store.selectStoreGeo();
            for (Map<String, Object> r : rows) {
                redis.opsForGeo().add(KEY_STORE,
                        new Point(((Number) r.get("lng")).doubleValue(),
                                ((Number) r.get("lat")).doubleValue()),
                        String.valueOf(r.get("code")));
            }
        } catch (Exception e) {
            log.debug("refresh geo:store fail: {}", e.getMessage());
        }
    }

    private void refreshWarehouses() {
        try {
            List<Map<String, Object>> rows = store.selectWarehouseGeo();
            for (Map<String, Object> r : rows) {
                redis.opsForGeo().add(KEY_WH,
                        new Point(((Number) r.get("lng")).doubleValue(),
                                ((Number) r.get("lat")).doubleValue()),
                        String.valueOf(r.get("code")));
            }
        } catch (Exception e) {
            log.debug("refresh geo:warehouse fail: {}", e.getMessage());
        }
    }

    /** Redis 挂时的距离降级：Java 内 Haversine。 */
    private List<Map<String, Object>> haversineStores(double x, double y, double radiusKm) {
        List<Map<String, Object>> rows = store.selectStoresForHaversine();
        return filterByDistance(rows, x, y, radiusKm, "lat", "lng");
    }

    private List<Map<String, Object>> haversineWarehouses(double x, double y, double radiusKm) {
        List<Map<String, Object>> rows = store.selectWarehousesForHaversine();
        return filterByDistance(rows, x, y, radiusKm, "lat", "lng");
    }

    private List<Map<String, Object>> filterByDistance(List<Map<String, Object>> rows,
                                                       double x, double y, double radiusKm,
                                                       String latKey, String lngKey) {
        List<Map<String, Object>> out = new ArrayList<>();
        for (Map<String, Object> r : rows) {
            double lat = ((Number) r.get(latKey)).doubleValue();
            double lng = ((Number) r.get(lngKey)).doubleValue();
            double d = haversine(y, x, lat, lng);
            if (d <= radiusKm) {
                r.put("distance_km", Math.round(d * 100) / 100.0);
                out.add(r);
            }
        }
        out.sort((a, b) -> Double.compare(
                ((Number) a.get("distance_km")).doubleValue(),
                ((Number) b.get("distance_km")).doubleValue()));
        return out;
    }

    public static double haversine(double lat1, double lon1, double lat2, double lon2) {
        double r = 6371;
        double dLat = Math.toRadians(lat2 - lat1);
        double dLon = Math.toRadians(lon2 - lon1);
        double a = Math.sin(dLat / 2) * Math.sin(dLat / 2)
                + Math.cos(Math.toRadians(lat1)) * Math.cos(Math.toRadians(lat2))
                * Math.sin(dLon / 2) * Math.sin(dLon / 2);
        return 2 * r * Math.asin(Math.sqrt(a));
    }
}
