package com.jxc.ws;

import jakarta.websocket.*;
import jakarta.websocket.server.ServerEndpoint;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

/**
 * 功能：WebSocket 库存预警推送（工程项 C）。
 * 数据流向：StockService 库存变动后检查安全线 → StockAlertWs.broadcast(json)
 *          → 浏览器 ws://host/ws/stock-alerts 收到即弹提示
 * 数据形状：{"type":"LOW_STOCK","product":"电饭煲","qty":5,"safety":20}
 */
@Component
@ServerEndpoint("/ws/stock-alerts")
public class StockAlertWs {
    private static final Logger log = LoggerFactory.getLogger(StockAlertWs.class);
    private static final Set<Session> SESSIONS = ConcurrentHashMap.newKeySet();

    @OnOpen
    public void onOpen(Session session) {
        SESSIONS.add(session);
        log.info("ws 连接 +1，当前 {} 个", SESSIONS.size());
    }

    @OnClose
    public void onClose(Session session) {
        SESSIONS.remove(session);
    }

    @OnError
    public void onError(Session session, Throwable t) {
        SESSIONS.remove(session);
    }

    @OnMessage
    public void onMessage(String msg) {
        // 客户端只收不发；收到 ping 忽略
    }

    /** A6：Redis 广播频道——多实例各自订阅回本地投递；未绑定/Redis 挂 → 降级直投本机。 */
    public static final String CHANNEL = "ws:stock-alerts";
    private static volatile org.springframework.data.redis.core.StringRedisTemplate redisTpl;
    /** 订阅成功才走频道（启动期 Redis 抖动 → false → broadcast 永远本地直投，不丢消息） */
    private static volatile boolean subscribed = false;

    /** 由 WsConfig 启动时注入（避免 @ServerEndpoint 实例拿不到 Spring 上下文）。 */
    static void bindRedis(org.springframework.data.redis.core.StringRedisTemplate t) {
        redisTpl = t;
    }

    static void setSubscribed(boolean s) {
        subscribed = s;
    }

    /**
     * 广播（A6 跨实例版）：已订阅 → 发 Redis 频道由各实例回投本地；
     * 未订阅（Redis 挂/订阅失败）→ 直接投本地（降级哲学：预警链路永不阻塞业务、
     * 订阅失效时宁可单机直投也不静默丢消息）。
     */
    public static void broadcast(String json) {
        org.springframework.data.redis.core.StringRedisTemplate t = redisTpl;
        if (t != null && subscribed) {
            try {
                t.convertAndSend(CHANNEL, json);
                return;
            } catch (Exception e) {
                log.warn("ws redis 广播失败，降级本地投递: {}", e.getMessage());
            }
        }
        sendLocal(json);
    }

    /** 本实例会话投递（Redis 订阅回调与降级路径共用）。 */
    static void sendLocal(String json) {
        if (SESSIONS.isEmpty()) {
            return;
        }
        for (Session s : SESSIONS) {
            try {
                synchronized (s) {
                    s.getBasicRemote().sendText(json);
                }
            } catch (IOException e) {
                SESSIONS.remove(s);
                log.debug("ws 发送失败，移除会话: {}", e.getMessage());
            }
        }
    }

    public static int online() {
        return SESSIONS.size();
    }
}
