package com.jxc.stock;

import com.jxc.JxcApplication;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.jdbc.core.JdbcTemplate;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.*;

/**
 * 功能：并发扣库存不超卖（乐观锁强度测试）。
 * 数据流向：50 线程持久竞争（冲突重读版本重试、库存不足即停）→ 成功次数必须=3，库存=10，永不为负。
 */
@SpringBootTest(classes = JxcApplication.class)
@ActiveProfiles("test")
class StockConcurrencyTest {

    @Autowired
    private StockService stock;

    @Autowired
    private JdbcTemplate jdbc;

    @Test
    void concurrentDeduct_neverOversells() throws Exception {
        // MySQL 持久库：先清旧数据保证可重复跑（H2 内存库无此问题）
        jdbc.update("DELETE FROM stock_flow WHERE product_id IN (SELECT id FROM product WHERE sku='SKU-CONC')");
        jdbc.update("DELETE FROM stock WHERE product_id IN (SELECT id FROM product WHERE sku='SKU-CONC')");
        jdbc.update("DELETE FROM product WHERE sku='SKU-CONC'");
        jdbc.update("INSERT INTO product(sku, name, category, unit_price, cost_price, safety_qty) "
                + "VALUES ('SKU-CONC', '并发测试品', '测试', 1, 1, 0)");
        Long pid = jdbc.queryForObject(
                "SELECT id FROM product WHERE sku='SKU-CONC'", Long.class);
        jdbc.update("INSERT INTO stock(product_id, warehouse, qty, version) VALUES (?, 'MAIN', 100, 0)", pid);

        int threads = 50;
        int each = 30; // 100/30 = 3 次能成功
        ExecutorService pool = Executors.newFixedThreadPool(threads);
        CountDownLatch start = new CountDownLatch(1);
        CountDownLatch done = new CountDownLatch(threads);
        AtomicInteger success = new AtomicInteger();
        AtomicInteger conflictOrShort = new AtomicInteger();

        for (int i = 0; i < threads; i++) {
            pool.submit(() -> {
                try {
                    start.await();
                    // 持久客户端竞争：冲突就重读版本重试，库存不足即停。
                    // （单发读版本是赌调度时序，成功次数会在 2~3 间抖；重试后确定性=3）
                    boolean ok = false;
                    for (int attempt = 0; attempt < 200; attempt++) {
                        var st = stock.get(pid, "MAIN");
                        long ver = ((Number) st.get("version")).longValue();
                        int q = ((Number) st.get("qty")).intValue();
                        if (q < each) {
                            break; // 库存不足，结束（不是冲突）
                        }
                        if (stock.deductWithVersion(pid, "MAIN", each, ver,
                                "TEST", "T" + Thread.currentThread().getId())) {
                            ok = true;
                            break;
                        }
                        // 版本冲突：极短退避后重读重试
                        Thread.sleep(0, 100_000);
                    }
                    if (ok) {
                        success.incrementAndGet();
                    } else {
                        conflictOrShort.incrementAndGet();
                    }
                } catch (Exception e) {
                    conflictOrShort.incrementAndGet();
                } finally {
                    done.countDown();
                }
            });
        }
        start.countDown();
        assertTrue(done.await(30, TimeUnit.SECONDS), "threads hung");
        pool.shutdownNow();

        var after = stock.get(pid, "MAIN");
        int qty = ((Number) after.get("qty")).intValue();

        assertEquals(3, success.get(), "100/30 只允许 3 次成功，实际=" + success.get());
        assertEquals(10, qty, "库存必须=10，实际=" + qty);
        assertTrue(qty >= 0, "绝不能超卖为负");
        assertEquals(threads, success.get() + conflictOrShort.get(), "每个线程必须有结论");
    }
}
