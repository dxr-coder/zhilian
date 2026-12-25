package com.jxc.ws;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Profile;
import org.springframework.context.event.EventListener;
import org.springframework.core.env.Environment;
import org.springframework.core.env.Profiles;
import org.springframework.data.redis.connection.RedisConnectionFactory;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.listener.ChannelTopic;
import org.springframework.data.redis.listener.RedisMessageListenerContainer;
import org.springframework.web.socket.server.standard.ServerEndpointExporter;

import java.nio.charset.StandardCharsets;

/**
 * WebSocket 端点导出（@ServerEndpoint 需要它才注册到容器）。
 * 仅 default profile（真实内嵌 Tomcat）创建——MOCK 测试没有 ServerContainer，创建会炸。
 * A6：Redis 频道订阅放在 ApplicationReadyEvent 之后挂——启动期 Redis 抖动只降级
 *     （broadcast 按订阅状态走本地直投），绝不拖垮应用启动（降级一等公民）。
 *     @EventListener 方法只允许 1 个事件参数，依赖走构造器注入。
 */
@Configuration
public class WsConfig {
    private static final Logger log = LoggerFactory.getLogger(WsConfig.class);

    private final Environment env;
    private final RedisConnectionFactory cf;
    private final StringRedisTemplate tpl;

    public WsConfig(Environment env, RedisConnectionFactory cf, StringRedisTemplate tpl) {
        this.env = env;
        this.cf = cf;
        this.tpl = tpl;
    }

    @Bean
    @Profile("default")
    public ServerEndpointExporter serverEndpointExporter() {
        return new ServerEndpointExporter();
    }

    /** 应用就绪后订阅预警频道；失败仅告警，broadcast 自动降级本地投递。 */
    @EventListener(ApplicationReadyEvent.class)
    public void subscribeWsAlertChannel(ApplicationReadyEvent event) {
        if (!env.acceptsProfiles(Profiles.of("default"))) {
            return; // 测试 profile：不订阅，broadcast 走本地直投（零测试扰动）
        }
        try {
            StockAlertWs.bindRedis(tpl);
            RedisMessageListenerContainer container = new RedisMessageListenerContainer();
            container.setConnectionFactory(cf);
            container.addMessageListener(
                    (message, pattern) -> StockAlertWs.sendLocal(
                            new String(message.getBody(), StandardCharsets.UTF_8)),
                    new ChannelTopic(StockAlertWs.CHANNEL));
            container.start();
            StockAlertWs.setSubscribed(true);
            log.info("ws 预警频道订阅成功 channel={}", StockAlertWs.CHANNEL);
        } catch (Exception e) {
            StockAlertWs.setSubscribed(false);
            log.warn("ws 预警频道订阅失败，降级本地投递: {}", e.getMessage());
        }
    }
}
