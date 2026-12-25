package com.jxc.knowledge;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.auth.UserSession;
import com.jxc.common.BizException;
import com.jxc.mapper.KnowledgeMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.client.RestTemplate;

import java.util.List;
import java.util.Map;

/**
 * 功能：知识库业务——制度/流程/口径文档 CRUD + 发布即向量索引（推 Python Chroma）。
 * 数据流向：保存/发布 knowledge_doc → PUBLISHED 时 POST Python /api/rag/index 切块向量化
 *          问句走 AiProxy /api/ai/knowledge/ask；下线 DELETE /api/rag/index/{id}。
 * 数据形状：doc {id,title,category,content,status}; 索引响应 {doc_id,chunks,collection,chunks_count}
 */
@Service
public class KnowledgeService {
    private static final Logger log = LoggerFactory.getLogger(KnowledgeService.class);

    private final KnowledgeMapper knowledge;
    private final AuditService audit;
    private final RestTemplate rest = new RestTemplate();
    private final String aiBaseUrl;

    public KnowledgeService(KnowledgeMapper knowledge, AuditService audit,
                            @Value("${jxc.ai-base-url}") String aiBaseUrl) {
        this.knowledge = knowledge;
        this.audit = audit;
        this.aiBaseUrl = aiBaseUrl;
    }

    public List<Map<String, Object>> list(String status) {
        String st = (status == null || status.isBlank()) ? null : status;
        return knowledge.selectList(st);
    }

    public Map<String, Object> get(long id) {
        List<Map<String, Object>> rows = knowledge.selectById(id);
        if (rows.isEmpty()) {
            throw BizException.notFound("知识文档不存在: " + id);
        }
        return rows.get(0);
    }

    /** 保存（新建或更新）。operator+ 可写。 */
    @Transactional
    public Map<String, Object> save(Long id, String title, String category, String content) {
        UserSession user = AuthContext.require(Role.OPERATOR);
        if (title == null || title.isBlank()) {
            throw BizException.badRequest("标题不能为空");
        }
        if (content == null || content.isBlank()) {
            throw BizException.badRequest("正文不能为空");
        }
        if (id == null) {
            knowledge.insertDoc(title.trim(),
                    category == null || category.isBlank() ? "通用" : category,
                    content, user.username());
            Long newId = knowledge.selectMaxId();
            audit.write(user.username(), "KNOWLEDGE_CREATE", "knowledge_doc",
                    String.valueOf(newId), null, title.trim());
            return get(newId);
        }
        Map<String, Object> old = get(id);
        knowledge.updateDoc(id, title.trim(),
                category == null || category.isBlank() ? "通用" : category,
                content, user.username());
        audit.write(user.username(), "KNOWLEDGE_UPDATE", "knowledge_doc",
                String.valueOf(id), String.valueOf(old.get("title")), title.trim());
        return get(id);
    }

    /**
     * 发布：状态 PUBLISHED + 推 Python 向量化。
     * 索引失败则回滚状态？——业务上先落库再尽力索引：索引失败返回 error 字段但不吞掉文档，
     * 可再点「重建索引」。面试口径：文档主数据在 Java，向量是派生索引可重建。
     */
    @Transactional
    public Map<String, Object> publish(long id) {
        UserSession user = AuthContext.require(Role.OPERATOR);
        Map<String, Object> doc = get(id);
        knowledge.publish(id, user.username());
        audit.write(user.username(), "KNOWLEDGE_PUBLISH", "knowledge_doc",
                String.valueOf(id), String.valueOf(doc.get("status")), "PUBLISHED");
        Map<String, Object> out = get(id);
        try {
            out.put("index", pushIndex(out));
        } catch (Exception e) {
            log.warn("publish index fail id={} err={}", id, e.getMessage());
            out.put("index_error", e.getMessage());
        }
        return out;
    }

    /** 下线：DRAFT + 删向量。 */
    @Transactional
    public Map<String, Object> unpublish(long id) {
        UserSession user = AuthContext.require(Role.OPERATOR);
        Map<String, Object> doc = get(id);
        knowledge.unpublish(id, user.username());
        audit.write(user.username(), "KNOWLEDGE_UNPUBLISH", "knowledge_doc",
                String.valueOf(id), String.valueOf(doc.get("status")), "DRAFT");
        try {
            rest.delete(aiBaseUrl + "/api/rag/index/" + id);
        } catch (Exception e) {
            log.warn("unpublish delete index fail id={} err={}", id, e.getMessage());
        }
        return get(id);
    }

    /** 重建索引（运维/演示）。 */
    public Map<String, Object> reindex(long id) {
        AuthContext.require(Role.OPERATOR);
        Map<String, Object> doc = get(id);
        if (!"PUBLISHED".equals(doc.get("status"))) {
            throw BizException.conflict("仅已发布文档可重建索引");
        }
        return pushIndex(doc);
    }

    @SuppressWarnings("unchecked")
    private Map<String, Object> pushIndex(Map<String, Object> doc) {
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        Map<String, Object> body = new java.util.HashMap<>();
        body.put("doc_id", String.valueOf(doc.get("id")));
        body.put("title", String.valueOf(doc.get("title")));
        body.put("category", String.valueOf(doc.get("category")));
        body.put("content", String.valueOf(doc.get("content")));
        // 检索侧门店权限：NULL=GLOBAL；非 NULL=门店私有（Python scope 过滤）
        Object storeId = doc.get("store_id");
        body.put("scope", storeId == null ? "GLOBAL" : String.valueOf(storeId));
        return rest.postForObject(aiBaseUrl + "/api/rag/index",
                new HttpEntity<>(body, headers), Map.class);
    }
}
