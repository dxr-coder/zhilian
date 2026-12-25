package com.jxc.common;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;

import java.time.Duration;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

/**
 * 功能：Redis 缓存层（工程项 A）——热点库存读缓存 + 空值防穿透 + 互斥锁重建 + 删除失败重试。
 * 数据流向：读 GET cache:stock:{id} → 命中返回；未命中抢 SET NX 锁 → 查库 → SET EX 回填
 *          写（扣/收入库存）→ DEL 删缓存；DEL 失败 → 后台重试 3 次（先更DB删缓存 + 最终一致）
 * 降级：Redis 连不上 → 全部直查 DB（业务不挂，只慢一点）。
 * 数据形状：cache:stock:1 = {"qty":100,"version":3} EX 60；空值 "NULL" EX 10
 */
@Component
public class RedisCacheService {
    private static final Logger log = LoggerFactory.getLogger(RedisCacheService.class);
    private static final Duration TTL = Duration.ofSeconds(60);
    private static final Duration NULL_TTL = Duration.ofSeconds(10);
    private static final Duration LOCK_TTL = Duration.ofSeconds(5);

    private final StringRedisTemplate redis;
    private final ExecutorService retryPool = Executors.newSingleThreadExecutor(r -> {
        Thread t = new Thread(r, "cache-evict-retry");
        t.setDaemon(true);
        return t;
    });

    /** Redis 是否可用（最近一次操作结果；初始 true 乐观探测）。 */
    private volatile boolean redisUp = true;

    public RedisCacheService(StringRedisTemplate redis) {
        this.redis = redis;
    }

    /**
     * 读缓存：value 为 JSON 串；"NULL" 表示缓存的空值（防穿透）。
     * @return 缓存值；null = 需要回源（含 Redis 挂了的情况）
     */
    public String get(String key) {
        try {
            String v = redis.opsForValue().get(key);
            redisUp = true;
            return v;
        } catch (Exception e) {
            if (redisUp) {
                log.warn("redis get 失败，降级直查 DB: {}", e.getMessage());
            }
            redisUp = false;
            return null;
        }
    }

    /** 写缓存（带 TTL）。失败只记日志，不影响主流程。 */
    public void set(String key, String value, Duration ttl) {
        try {
            redis.opsForValue().set(key, value, ttl);
            redisUp = true;
        } catch (Exception e) {
            redisUp = false;
            log.debug("redis set 失败: {}", e.getMessage());
        }
    }

    /**
     * 删缓存（先更 DB 后删这里调用）。
     * 删除失败 → 后台重试 3 次（间隔 200ms/1s/3s），保证最终一致——面试「删失败怎么办」的落地。
     */
    public void evict(String key) {
        try {
            redis.delete(key);
            redisUp = true;
        } catch (Exception e) {
            redisUp = false;
            log.warn("redis 删缓存失败，进入重试队列 key={} err={}", key, e.getMessage());
            scheduleEvictRetry(key, 0);
        }
    }

    private void scheduleEvictRetry(String key, int attempt) {
        if (attempt >= 3) {
            log.error("删缓存重试 3 次仍失败，等 TTL 自愈 key={}", key);
            return;
        }
        long delay = attempt == 0 ? 200 : (attempt == 1 ? 1000 : 3000);
        retryPool.submit(() -> {
            try {
                Thread.sleep(delay);
                redis.delete(key);
                log.info("删缓存重试成功 attempt={} key={}", attempt + 1, key);
            } catch (Exception e) {
                scheduleEvictRetry(key, attempt + 1);
            }
        });
    }

    /**
     * 互斥锁重建：SET NX EX 抢锁；抢到的查库回填，没抢到的短暂等待后重读缓存。
     * @return true = 你负责重建；false = 没抢到锁（调用方重读缓存或直接查库兜底）
     */
    public boolean tryLock(String lockKey) {
        try {
            Boolean ok = redis.opsForValue().setIfAbsent(lockKey, "1", LOCK_TTL);
            redisUp = true;
            return Boolean.TRUE.equals(ok);
        } catch (Exception e) {
            redisUp = false;
            return true; // Redis 挂了：没有锁可抢，直接查库（降级）
        }
    }

    public void unlock(String lockKey) {
        try {
            redis.delete(lockKey);
        } catch (Exception e) {
            log.debug("unlock 失败(将随 TTL 过期): {}", e.getMessage());
        }
    }

    /** 等锁方短暂 sleep 后重读。 */
    public void waitFor(long ms) {
        try {
            TimeUnit.MILLISECONDS.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    public boolean isRedisUp() {
        return redisUp;
    }

    // ===== 库存专用快捷方法 =====

    public String stockKey(long productId, String wh) {
        return "cache:stock:" + productId + "@" + wh;
    }
}
