package com.jxc.knowledge;

import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.auth.UserSession;
import com.jxc.mapper.KnowledgeMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;

/**
 * 功能：启动时把已发布知识文档推到 Python 向量库（索引是派生数据，可重建）。
 * 数据流向：Spring 启动 → 查 PUBLISHED → KnowledgeService.reindex（系统身份，不走 HTTP 登录）
 * 数据形状：日志 "knowledge bootstrap indexed=6 fail=0 total=6"
 */
@Component
public class KnowledgeIndexBootstrap implements ApplicationRunner {
    private static final Logger log = LoggerFactory.getLogger(KnowledgeIndexBootstrap.class);

    private final KnowledgeMapper knowledgeMapper;
    private final KnowledgeService knowledge;

    public KnowledgeIndexBootstrap(KnowledgeMapper knowledgeMapper, KnowledgeService knowledge) {
        this.knowledgeMapper = knowledgeMapper;
        this.knowledge = knowledge;
    }

    @Override
    public void run(ApplicationArguments args) {
        List<Map<String, Object>> rows = knowledgeMapper.selectPublishedIds();
        int ok = 0;
        int fail = 0;
        // 启动线程无 AuthContext；reindex 会 require(OPERATOR) → 先设系统身份
        try {
            AuthContext.set(new UserSession("system", Role.ADMIN));
            for (Map<String, Object> r : rows) {
                long id = ((Number) r.get("id")).longValue();
                try {
                    knowledge.reindex(id);
                    ok++;
                } catch (Exception e) {
                    fail++;
                    log.warn("knowledge bootstrap reindex fail id={} err={}", id, e.getMessage());
                }
            }
        } finally {
            AuthContext.clear();
        }
        log.info("knowledge bootstrap indexed={} fail={} total={}", ok, fail, rows.size());
    }
}
