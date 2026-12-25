package com.jxc.seckill;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.data.redis.connection.stream.Consumer;
import org.springframework.data.redis.connection.stream.ReadOffset;
import org.springframework.data.redis.connection.stream.StreamOffset;
import org.springframework.data.redis.connection.stream.StreamReadOptions;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;

import jakarta.annotation.PostConstruct;
import java.time.Duration;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 功能：秒杀 Stream 消费者（黑马 VoucherOrderHandler 同构）——单线程轮询 + pending 兜底
 * 数据流向：@PostConstruct 线程循环 XREADGROUP(GROUP g1 c1, > 新消息)
 *          → SeckillService.fulfill 落库 → XACK
 *          异常 → 不 ACK 留在 pending → handlePending 从 0 重读重试；二次失败记日志放弃
 * 面试要点：Stream 消费组分摊、XACK 确认、pending=已读未确认可重放。
 */
@Component
public class SeckillConsumer {
    private static final Logger log = LoggerFactory.getLogger(SeckillConsumer.class);
    private static final String GROUP = "g1";
    private static final String CONSUMER = "c1";
    private static final String STREAM = SeckillService.STREAM_KEY;

    private final StringRedisTemplate redis;
    private final SeckillService seckill;
    private volatile boolean running = true;

    public SeckillConsumer(StringRedisTemplate redis, SeckillService seckill) {
        this.redis = redis;
        this.seckill = seckill;
    }

    @PostConstruct
    void start() {
        ensureGroup();
        Thread t = new Thread(this::loop, "seckill-consumer");
        t.setDaemon(true);
        t.start();
        log.info("seckill consumer started (group={}, consumer={})", GROUP, CONSUMER);
    }

    private void ensureGroup() {
        try {
            redis.opsForStream().createGroup(STREAM, ReadOffset.from("0"), GROUP);
        } catch (Exception e) {
            // 组已存在或流不存在：忽略（首次 XADD 前流可能不存在）
        }
    }

    private void loop() {
        while (running) {
            try {
                List<MapRecordLike> msgs = readNew();
                if (msgs == null || msgs.isEmpty()) {
                    // 顺带扫 pending（上次失败的）
                    handlePending();
                    Thread.sleep(300);
                    continue;
                }
                for (MapRecordLike m : msgs) {
                    try {
                        handle(m);
                        ack(m.id);
                    } catch (Exception e) {
                        log.error("seckill handle fail id={} err={}", m.id, e.getMessage());
                        // 不 ACK → 留 pending，下轮 handlePending 重试
                    }
                }
            } catch (InterruptedException ie) {
                Thread.currentThread().interrupt();
                break;
            } catch (Exception e) {
                log.error("seckill loop error: {}", e.getMessage());
                try {
                    Thread.sleep(1000);
                } catch (InterruptedException ie) {
                    Thread.currentThread().interrupt();
                    break;
                }
            }
        }
    }

    /** pending 兜底：读已读未确认的消息（offset=0 起），再处理一轮。 */
    private void handlePending() {
        try {
            List<MapRecordLike> pend = readFrom("0");
            if (pend == null || pend.isEmpty()) {
                return;
            }
            for (MapRecordLike m : pend) {
                try {
                    handle(m);
                    ack(m.id);
                } catch (Exception e) {
                    log.error("seckill pending retry fail id={} err={}（放弃该消息）",
                            m.id, e.getMessage());
                    ack(m.id); // 二次失败：放弃并 ACK，避免死循环；审计里有 FAILED 留痕
                }
            }
        } catch (Exception e) {
            log.warn("handlePending error: {}", e.getMessage());
        }
    }

    private List<MapRecordLike> readNew() {
        try {
            var records = redis.opsForStream().read(
                    Consumer.from(GROUP, CONSUMER),
                    StreamReadOptions.empty().count(1).block(Duration.ofSeconds(2)),
                    StreamOffset.create(STREAM, ReadOffset.lastConsumed()));
            return wrap(records);
        } catch (Exception e) {
            // 流尚未创建（首次秒杀前）或组丢失 → 懒建组，下轮再读
            ensureGroup();
            return List.of();
        }
    }

    private List<MapRecordLike> readFrom(String offset) {
        var records = redis.opsForStream().read(
                Consumer.from(GROUP, CONSUMER),
                StreamReadOptions.empty().count(10),
                StreamOffset.create(STREAM, ReadOffset.from(offset)));
        return wrap(records);
    }

    private List<MapRecordLike> wrap(
            List<org.springframework.data.redis.connection.stream.MapRecord<String, Object, Object>> records) {
        if (records == null) {
            return List.of();
        }
        return records.stream().map(r -> {
            MapRecordLike m = new MapRecordLike();
            m.id = r.getId() == null ? null : r.getId().getValue();
            m.body = r.getValue();  // MapRecord 继承 Record：消息体=getValue()
            return m;
        }).toList();
    }

    private void ack(String id) {
        try {
            redis.opsForStream().acknowledge(STREAM, GROUP, id);
        } catch (Exception e) {
            log.warn("ack fail id={}: {}", id, e.getMessage());
        }
    }

    private void handle(MapRecordLike m) {
        Map<Object, Object> raw = m.body;
        Map<String, Object> body = new HashMap<>();
        if (raw != null) {
            raw.forEach((k, v) -> body.put(String.valueOf(k), v));
        }
        String orderNo = str(body.get("order_no"));
        String buyer = str(body.get("buyer"));
        String unitPrice = str(body.get("unit_price"));
        long actId = Long.parseLong(str(body.get("activity_id")));
        Map<String, Object> prod = seckill.activityProduct(actId);
        long productId = ((Number) prod.get("product_id")).longValue();
        seckill.fulfill(orderNo, actId, buyer, unitPrice, productId, 1);
    }

    private static String str(Object o) {
        return o == null ? "" : String.valueOf(o);
    }

    private static final class MapRecordLike {
        String id;                 // RecordId.getValue()
        Map<Object, Object> body;  // Stream 消息体
    }
}
