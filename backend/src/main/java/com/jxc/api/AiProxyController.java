package com.jxc.api;

import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.auth.UserSession;
import com.jxc.common.RequestIdFilter;
import com.jxc.common.Result;
import com.jxc.stock.StockService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.client.RestTemplate;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 功能：AI 代理——前端只打 Java，由 Java 转发问数到 Python，并下发真实 user_role。
 * 数据流向：POST /api/ai/nl2query（登录）→ JWT 角色映射 → Python /api/nl2query
 *          + X-Request-Id 透传；AI 挂/超时 → 503 降级（业务不挂）。
 * 数据形状：下发 {"question":"...","user_role":"VIEWER","request_id":"7f3a..."}
 */
@RestController
@RequestMapping("/api/ai")
public class AiProxyController {
    private static final Logger log = LoggerFactory.getLogger(AiProxyController.class);

    private final RestTemplate rest;
    private final String aiBaseUrl;
    private final StockService stock;
    private final com.jxc.store.StoreScope storeScope;
    private final com.jxc.audit.AuditService audit;
    private final org.springframework.jdbc.core.JdbcTemplate jdbc;

    public AiProxyController(@Value("${jxc.ai-base-url}") String aiBaseUrl, StockService stock,
                             com.jxc.store.StoreScope storeScope,
                             com.jxc.audit.AuditService audit,
                             org.springframework.jdbc.core.JdbcTemplate jdbc) {
        this.aiBaseUrl = aiBaseUrl;
        this.stock = stock;
        this.storeScope = storeScope;
        this.audit = audit;
        this.jdbc = jdbc;
        // Agent/知识库走 LLM 可达数十秒；连接 3s、读 150s，避免默认无限挂死
        SimpleClientHttpRequestFactory factory = new SimpleClientHttpRequestFactory();
        factory.setConnectTimeout(3_000);
        factory.setReadTimeout(150_000);
        this.rest = new RestTemplate(factory);
    }

    public record NlReq(String question) {}

    @PostMapping("/nl2query")
    public Result<Map<String, Object>> nl2query(@RequestBody NlReq req) {
        UserSession user = AuthContext.requireLogin();
        if (req.question() == null || req.question().isBlank()) {
            return Result.fail(400, "question 不能为空");
        }
        String rid = MDC.get(RequestIdFilter.MDC_KEY);
        try {
            HttpHeaders headers = new HttpHeaders();
            headers.setContentType(MediaType.APPLICATION_JSON);
            if (rid != null) {
                headers.set(RequestIdFilter.HEADER, rid);
            }
            // 角色：JWT 的 VIEWER/OPERATOR/ADMIN → Python 小写 viewer/operator/admin
            String role = user.role().name().toLowerCase();
            Map<String, Object> body = new HashMap<>();
            body.put("question", req.question());
            body.put("user_role", role);
            body.put("request_id", rid == null ? "" : rid);
            Long storeId = storeScope.currentStoreId();
            if (storeId != null) {
                body.put("store_id", storeId);  // 行级权限：门店范围下发问数
            }
            @SuppressWarnings("unchecked")
            Map<String, Object> aiResp = rest.postForObject(
                    aiBaseUrl + "/api/nl2query",
                    new HttpEntity<>(body, headers),
                    Map.class);
            log.info("nl2query ok user={} role={} rid={}", user.username(), role, rid);
            return Result.ok(aiResp);
        } catch (Exception e) {
            log.warn("nl2query ai down rid={} err={}", rid, e.getMessage());
            return Result.fail(503, "AI 服务暂不可用: " + e.getMessage());
        }
    }

    @GetMapping("/ping")
    public Result<Map<String, Object>> ping() {
        AuthContext.requireLogin();
        try {
            Map<?, ?> h = rest.getForObject(aiBaseUrl + "/health", Map.class);
            return Result.ok(Map.of("ai", h));
        } catch (Exception e) {
            return Result.fail(503, "AI 服务不可达: " + e.getMessage());
        }
    }

    public record HistoryTurn(String question, String answer) {}

    public record KnowledgeAskReq(String question, List<HistoryTurn> history, String sessionId) {}

    /** 知识库问答代理：JWT 登录即可问（viewer+），转 Python LangGraph RAG。 */
    @PostMapping("/knowledge/ask")
    public Result<Map<String, Object>> knowledgeAsk(@RequestBody KnowledgeAskReq req) {
        UserSession user = AuthContext.requireLogin();
        if (req.question() == null || req.question().isBlank()) {
            return Result.fail(400, "question 不能为空");
        }
        String rid = MDC.get(RequestIdFilter.MDC_KEY);
        try {
            HttpHeaders headers = new HttpHeaders();
            headers.setContentType(MediaType.APPLICATION_JSON);
            if (rid != null) {
                headers.set(RequestIdFilter.HEADER, rid);
            }
            Map<String, Object> body = new HashMap<>();
            body.put("question", req.question());
            if (req.history() != null && !req.history().isEmpty()) {
                body.put("history", req.history());
            }
            if (req.sessionId() != null && !req.sessionId().isBlank()) {
                body.put("session_id", req.sessionId().trim());
            }
            Long kid = storeScope.currentStoreId();
            if (kid != null) {
                body.put("scope", String.valueOf(kid));
            }
            @SuppressWarnings("unchecked")
            Map<String, Object> aiResp = rest.postForObject(
                    aiBaseUrl + "/api/rag/ask",
                    new HttpEntity<>(body, headers),
                    Map.class);
            log.info("knowledge ask ok user={} rid={} status={}",
                    user.username(), rid, aiResp == null ? null : aiResp.get("status"));
            // 问答审计挂链：谁问了什么进 SHA-256 哈希链（截断防 PII 过长）
            try {
                String status = aiResp == null ? "?" : String.valueOf(aiResp.get("status"));
                audit.write(user.username(), "KNOWLEDGE_ASK", "knowledge_qa", null,
                        req.question().length() > 120
                                ? req.question().substring(0, 120) : req.question(),
                        "status=" + status);
            } catch (Exception ignore) {
                // 审计失败不影响问答
            }
            return Result.ok(aiResp);
        } catch (Exception e) {
            log.warn("knowledge ask ai down rid={} err={}", rid, e.getMessage());
            return Result.fail(503, "AI 知识库暂不可用: " + e.getMessage());
        }
    }

    /** SSE 流式问答代理：Java 透传 Python 的 text/event-stream（前端打字机体验）。 */
    @PostMapping("/knowledge/ask_stream")
    public org.springframework.web.servlet.mvc.method.annotation.SseEmitter knowledgeAskStream(
            @RequestBody KnowledgeAskReq req) {
        UserSession user = AuthContext.requireLogin();
        org.springframework.web.servlet.mvc.method.annotation.SseEmitter emitter =
                new org.springframework.web.servlet.mvc.method.annotation.SseEmitter(180_000L);
        String rid = MDC.get(RequestIdFilter.MDC_KEY);
        try {
            Map<String, Object> body = new HashMap<>();
            body.put("question", req.question());
            if (req.history() != null && !req.history().isEmpty()) {
                body.put("history", req.history());
            }
            if (req.sessionId() != null && !req.sessionId().isBlank()) {
                body.put("session_id", req.sessionId().trim());
            }
            Long kid = storeScope.currentStoreId();
            if (kid != null) {
                body.put("scope", String.valueOf(kid));
            }
            String json = new com.fasterxml.jackson.databind.ObjectMapper()
                    .writeValueAsString(body);
            java.net.http.HttpClient client = java.net.http.HttpClient.newHttpClient();
            java.net.http.HttpRequest httpReq = java.net.http.HttpRequest.newBuilder()
                    .uri(java.net.URI.create(aiBaseUrl + "/api/rag/ask_stream"))
                    .header("Content-Type", "application/json")
                    .header("Accept", "text/event-stream")
                    .POST(java.net.http.HttpRequest.BodyPublishers.ofString(json))
                    .timeout(java.time.Duration.ofSeconds(170))
                    .build();
            client.sendAsync(httpReq, java.net.http.HttpResponse.BodyHandlers.ofLines())
                    .thenAccept(resp -> {
                        try {
                            for (String line : (Iterable<String>) resp.body()::iterator) {
                                if (line == null || line.isBlank()) {
                                    continue;
                                }
                                emitter.send(org.springframework.web.servlet.mvc.method.annotation.SseEmitter
                                        .event().data(line));
                            }
                            emitter.complete();
                        } catch (Exception e) {
                            emitter.completeWithError(e);
                        }
                    })
                    .exceptionally(e -> {
                        emitter.completeWithError(e);
                        return null;
                    });
            log.info("ask_stream start user={} rid={}", user.username(), rid);
        } catch (Exception e) {
            try {
                emitter.send(org.springframework.web.servlet.mvc.method.annotation.SseEmitter.event()
                        .data("{\"type\":\"error\",\"msg\":\""
                                + e.getMessage() + "\"}"));
                emitter.complete();
            } catch (Exception ignore) {
                // ignore
            }
        }
        return emitter;
    }

    /** 问答反馈（点赞/点踩）——点踩进 qa_feedback，可导出为评测集追加题。 */
    @PostMapping("/knowledge/feedback")
    public Result<Map<String, Object>> knowledgeFeedback(@RequestBody FeedbackReq req) {
        UserSession user = AuthContext.requireLogin();
        if (req.question() == null || req.question().isBlank()
                || req.vote() == null
                || !("up".equals(req.vote()) || "down".equals(req.vote()))) {
            return Result.fail(400, "question/vote 不合法");
        }
        try {
            jdbc.update(
                    "INSERT INTO qa_feedback(question, answer, vote, user_name, source_doc) "
                            + "VALUES (?,?,?,?,?)",
                    req.question().length() > 500
                            ? req.question().substring(0, 500) : req.question(),
                    req.answer() == null ? null
                            : (req.answer().length() > 2000
                                    ? req.answer().substring(0, 2000) : req.answer()),
                    req.vote(), user.username(), req.sourceDoc());
            return Result.ok(Map.of("recorded", true));
        } catch (Exception e) {
            return Result.fail(500, "反馈记录失败: " + e.getMessage());
        }
    }

    /** 导出点踩题为评测集格式（down 的按 question 去重）。 */
    @GetMapping("/knowledge/feedback/export")
    public Result<List<Map<String, Object>>> knowledgeFeedbackExport() {
        AuthContext.require(Role.OPERATOR);
        return Result.ok(jdbc.queryForList(
                "SELECT DISTINCT question, answer, source_doc FROM qa_feedback "
                        + "WHERE vote='down' ORDER BY id DESC LIMIT 200"));
    }

    public record FeedbackReq(String question, String answer, String vote,
                              String sourceDoc) {}

    /** 最近会话列表（前端侧栏历史入口）。 */
    @GetMapping("/knowledge/sessions")
    public Result<Map<String, Object>> knowledgeSessions() {
        AuthContext.requireLogin();
        try {
            @SuppressWarnings("unchecked")
            Map<String, Object> aiResp = rest.getForObject(
                    aiBaseUrl + "/api/rag/sessions", Map.class);
            return Result.ok(aiResp);
        } catch (Exception e) {
            return Result.fail(503, "AI 会话服务暂不可用: " + e.getMessage());
        }
    }

    /** 取会话历史（摘要+近2轮）——前端刷新恢复。 */
    @GetMapping("/knowledge/session/{sid}")
    public Result<Map<String, Object>> knowledgeSessionGet(@PathVariable String sid) {
        AuthContext.requireLogin();
        try {
            @SuppressWarnings("unchecked")
            Map<String, Object> aiResp = rest.getForObject(
                    aiBaseUrl + "/api/rag/session/" + sid, Map.class);
            return Result.ok(aiResp);
        } catch (Exception e) {
            return Result.fail(503, "AI 会话服务暂不可用: " + e.getMessage());
        }
    }

    /** 删除会话。 */
    @DeleteMapping("/knowledge/session/{sid}")
    public Result<Map<String, Object>> knowledgeSessionDelete(@PathVariable String sid) {
        AuthContext.requireLogin();
        try {
            java.net.URI uri = java.net.URI.create(
                    aiBaseUrl + "/api/rag/session/" + sid);
            org.springframework.http.ResponseEntity<String> resp =
                    rest.exchange(uri, org.springframework.http.HttpMethod.DELETE,
                            new HttpEntity<>(headers0()), String.class);
            @SuppressWarnings("unchecked")
            Map<String, Object> aiResp = resp.getBody() == null ? Map.of()
                    : new com.fasterxml.jackson.databind.ObjectMapper()
                            .readValue(resp.getBody(), Map.class);
            return Result.ok(aiResp);
        } catch (Exception e) {
            return Result.fail(503, "AI 会话服务暂不可用: " + e.getMessage());
        }
    }

    private HttpHeaders headers0() {
        HttpHeaders h = new HttpHeaders();
        String rid = MDC.get(RequestIdFilter.MDC_KEY);
        if (rid != null) {
            h.set(RequestIdFilter.HEADER, rid);
        }
        return h;
    }

    /** 召回预览（只检索）。 */
    @PostMapping("/knowledge/retrieve")
    public Result<Map<String, Object>> knowledgeRetrieve(@RequestBody KnowledgeAskReq req) {
        AuthContext.requireLogin();
        if (req.question() == null || req.question().isBlank()) {
            return Result.fail(400, "question 不能为空");
        }
        try {
            HttpHeaders headers = new HttpHeaders();
            headers.setContentType(MediaType.APPLICATION_JSON);
            Map<String, Object> rbody = new HashMap<>();
            rbody.put("question", req.question());
            Long rsid = storeScope.currentStoreId();
            if (rsid != null) {
                rbody.put("scope", String.valueOf(rsid));
            }
            @SuppressWarnings("unchecked")
            Map<String, Object> aiResp = rest.postForObject(
                    aiBaseUrl + "/api/rag/retrieve",
                    new HttpEntity<>(rbody, headers),
                    Map.class);
            return Result.ok(aiResp);
        } catch (Exception e) {
            return Result.fail(503, "AI 知识库暂不可用: " + e.getMessage());
        }
    }

    /** PDF 知识入库代理：multipart → base64 → Python /api/rag/index-pdf。 */
    @PostMapping("/knowledge/pdf")
    public Result<Map<String, Object>> knowledgePdf(
            @RequestParam("file") org.springframework.web.multipart.MultipartFile file,
            @RequestParam(defaultValue = "GLOBAL") String scope,
            @RequestParam(defaultValue = "导入") String category) throws java.io.IOException {
        UserSession user = AuthContext.requireLogin();
        String rid = MDC.get(RequestIdFilter.MDC_KEY);
        try {
            HttpHeaders headers = new HttpHeaders();
            headers.setContentType(MediaType.APPLICATION_JSON);
            if (rid != null) {
                headers.set(RequestIdFilter.HEADER, rid);
            }
            Map<String, Object> body = new HashMap<>();
            body.put("filename", file.getOriginalFilename() == null ? "document.pdf"
                    : file.getOriginalFilename());
            body.put("content_b64", java.util.Base64.getEncoder().encodeToString(file.getBytes()));
            body.put("scope", scope);
            body.put("category", category);
            body.put("title", "");
            @SuppressWarnings("unchecked")
            Map<String, Object> aiResp = rest.postForObject(
                    aiBaseUrl + "/api/rag/index-pdf",
                    new HttpEntity<>(body, headers), Map.class);
            log.info("knowledge pdf ok user={} file={} rid={}", user.username(),
                    file.getOriginalFilename(), rid);
            return Result.ok(aiResp);
        } catch (Exception e) {
            log.warn("knowledge pdf ai down rid={} err={}", rid, e.getMessage());
            return Result.fail(503, "PDF 入库暂不可用: " + e.getMessage());
        }
    }

    public record AgentAskReq(String question) {}

    /** 多工具 ReAct Agent 代理：JWT 登录 → Python /api/agent/ask。 */
    @PostMapping("/agent/ask")
    public Result<Map<String, Object>> agentAsk(@RequestBody AgentAskReq req) {
        UserSession user = AuthContext.requireLogin();
        if (req.question() == null || req.question().isBlank()) {
            return Result.fail(400, "question 不能为空");
        }
        String rid = MDC.get(RequestIdFilter.MDC_KEY);
        try {
            HttpHeaders headers = new HttpHeaders();
            headers.setContentType(MediaType.APPLICATION_JSON);
            if (rid != null) {
                headers.set(RequestIdFilter.HEADER, rid);
            }
            String role = user.role().name().toLowerCase();
            Map<String, Object> body = new HashMap<>();
            body.put("question", req.question());
            body.put("user_role", role);
            Long storeId = storeScope.currentStoreId();
            if (storeId != null) {
                body.put("store_id", storeId);  // Agent 里 nl2query 同样带门店范围
            }
            @SuppressWarnings("unchecked")
            Map<String, Object> aiResp = rest.postForObject(
                    aiBaseUrl + "/api/agent/ask",
                    new HttpEntity<>(body, headers),
                    Map.class);
            log.info("agent ask ok user={} role={} rid={} tools={}",
                    user.username(), role, rid,
                    aiResp == null ? null : aiResp.get("tools_used"));
            return Result.ok(aiResp);
        } catch (Exception e) {
            log.warn("agent ask ai down rid={} err={}", rid, e.getMessage());
            return Result.fail(503, "AI Agent 暂不可用: " + e.getMessage());
        }
    }

    /** 库存建议代理：未传 items 时注入 Java 真实库存，再转发 Python /api/suggest。 */
    @PostMapping("/suggest")
    public Result<Map<String, Object>> suggest(@RequestBody(required = false) Map<String, Object> body) {
        AuthContext.requireLogin();
        try {
            HttpHeaders headers = new HttpHeaders();
            headers.setContentType(MediaType.APPLICATION_JSON);
            String rid = MDC.get(RequestIdFilter.MDC_KEY);
            if (rid != null) {
                headers.set(RequestIdFilter.HEADER, rid);
            }
            Map<String, Object> payload = body == null ? new HashMap<>() : new HashMap<>(body);
            Object items = payload.get("items");
            boolean empty = items == null
                    || (items instanceof List<?> list && list.isEmpty());
            if (empty) {
                payload.put("items", stock.listForSuggest());
            }
            @SuppressWarnings("unchecked")
            Map<String, Object> aiResp = rest.postForObject(
                    aiBaseUrl + "/api/suggest",
                    new HttpEntity<>(payload, headers),
                    Map.class);
            return Result.ok(aiResp);
        } catch (Exception e) {
            return Result.fail(503, "AI 建议服务不可用: " + e.getMessage());
        }
    }

    public record OcrImageReq(String image_base64, String target) {}

    /** 图片 OCR 代理：转 Python /api/ocr/image（rapidocr）。 */
    @PostMapping("/ocr/image")
    public Result<Map<String, Object>> ocrImage(@RequestBody OcrImageReq req) {
        AuthContext.requireLogin();
        if (req.image_base64() == null || req.image_base64().isBlank()) {
            return Result.fail(400, "请上传图片");
        }
        try {
            HttpHeaders headers = new HttpHeaders();
            headers.setContentType(MediaType.APPLICATION_JSON);
            Map<String, Object> body = Map.of(
                    "image_base64", req.image_base64(),
                    "target", req.target() == null ? "purchase" : req.target());
            @SuppressWarnings("unchecked")
            Map<String, Object> aiResp = rest.postForObject(
                    aiBaseUrl + "/api/ocr/image",
                    new HttpEntity<>(body, headers),
                    Map.class);
            return Result.ok(aiResp);
        } catch (Exception e) {
            return Result.fail(503, "OCR 服务不可用: " + e.getMessage());
        }
    }

    // ========== 批次① 专用 Agent 代理：比价 / 付款计划 / 催收 ==========

    public record CompareReq(String sku, String kw) {}
    public record PayplanReq(Integer days) {}
    public record CollectReq() {}

    /** 采购比价 Agent：转 Python /api/agent/compare。 */
    @PostMapping("/agent/compare")
    public Result<Map<String, Object>> agentCompare(@RequestBody(required = false) CompareReq req) {
        UserSession user = AuthContext.requireLogin();
        Map<String, Object> body = new HashMap<>();
        body.put("sku", req == null || req.sku() == null ? "" : req.sku());
        body.put("kw", req == null || req.kw() == null ? "" : req.kw());
        body.put("user_role", user.role().name().toLowerCase());
        return forwardAgent("/api/agent/compare", body, user);
    }

    /** 付款计划 Agent：转 Python /api/agent/payplan。 */
    @PostMapping("/agent/payplan")
    public Result<Map<String, Object>> agentPayplan(@RequestBody(required = false) PayplanReq req) {
        UserSession user = AuthContext.requireLogin();
        Map<String, Object> body = new HashMap<>();
        body.put("days", req == null || req.days() == null ? 7 : req.days());
        body.put("user_role", user.role().name().toLowerCase());
        return forwardAgent("/api/agent/payplan", body, user);
    }

    /** 催收 Agent：转 Python /api/agent/collect。 */
    @PostMapping("/agent/collect")
    public Result<Map<String, Object>> agentCollect(@RequestBody(required = false) CollectReq req) {
        UserSession user = AuthContext.requireLogin();
        Map<String, Object> body = new HashMap<>();
        body.put("user_role", user.role().name().toLowerCase());
        return forwardAgent("/api/agent/collect", body, user);
    }

    public record WarrantyReq(String serial_no) {}

    /** 在保判断 Agent：转 Python /api/agent/warranty。 */
    @PostMapping("/agent/warranty")
    public Result<Map<String, Object>> agentWarranty(@RequestBody WarrantyReq req) {
        UserSession user = AuthContext.requireLogin();
        if (req.serial_no() == null || req.serial_no().isBlank()) {
            return Result.fail(400, "serial_no 不能为空");
        }
        Map<String, Object> body = new HashMap<>();
        body.put("serial_no", req.serial_no());
        body.put("user_role", user.role().name().toLowerCase());
        return forwardAgent("/api/agent/warranty", body, user);
    }

    public record QuoteAgentReq(String sku, String customer_level, Integer qty) {}
    public record DeliveryAgentReq(String kw) {}

    /** 智能报价 Agent。 */
    @PostMapping("/agent/quote")
    public Result<Map<String, Object>> agentQuote(@RequestBody(required = false) QuoteAgentReq req) {
        UserSession user = AuthContext.requireLogin();
        Map<String, Object> body = new HashMap<>();
        body.put("sku", req == null || req.sku() == null ? "SKU-001" : req.sku());
        body.put("customer_level",
                req == null || req.customer_level() == null ? "NORMAL" : req.customer_level());
        body.put("qty", req == null || req.qty() == null ? 1 : req.qty());
        body.put("user_role", user.role().name().toLowerCase());
        return forwardAgent("/api/agent/quote", body, user);
    }

    /** 在途查询 Agent。 */
    @PostMapping("/agent/delivery")
    public Result<Map<String, Object>> agentDelivery(@RequestBody(required = false) DeliveryAgentReq req) {
        UserSession user = AuthContext.requireLogin();
        Map<String, Object> body = new HashMap<>();
        body.put("kw", req == null || req.kw() == null ? "" : req.kw());
        body.put("user_role", user.role().name().toLowerCase());
        return forwardAgent("/api/agent/delivery", body, user);
    }

    /** 滞销清理 Agent。 */
    @PostMapping("/agent/slowmov")
    public Result<Map<String, Object>> agentSlowmov(@RequestBody(required = false) Object req) {
        UserSession user = AuthContext.requireLogin();
        Map<String, Object> body = new HashMap<>();
        body.put("user_role", user.role().name().toLowerCase());
        return forwardAgent("/api/agent/slowmov", body, user);
    }

    /** 压轴：经营诊断报告 Agent（LangGraph 多工具编排）。 */
    @PostMapping("/agent/diagnosis")
    public Result<Map<String, Object>> agentDiagnosis() {
        UserSession user = AuthContext.requireLogin();
        Map<String, Object> body = new HashMap<>();
        body.put("user_role", user.role().name().toLowerCase());
        Long storeId = storeScope.currentStoreId();
        if (storeId != null) {
            body.put("store_id", storeId);
        }
        return forwardAgent("/api/agent/diagnosis", body, user);
    }

    private Result<Map<String, Object>> forwardAgent(String path, Map<String, Object> body,
                                                     UserSession user) {
        String rid = MDC.get(RequestIdFilter.MDC_KEY);
        try {
            HttpHeaders headers = new HttpHeaders();
            headers.setContentType(MediaType.APPLICATION_JSON);
            if (rid != null) {
                headers.set(RequestIdFilter.HEADER, rid);
            }
            @SuppressWarnings("unchecked")
            Map<String, Object> aiResp = rest.postForObject(
                    aiBaseUrl + path, new HttpEntity<>(body, headers), Map.class);
            log.info("agent {} ok user={} role={} rid={} tools={}",
                    path, user.username(), user.role(), rid,
                    aiResp == null ? null : aiResp.get("tools_used"));
            return Result.ok(aiResp);
        } catch (Exception e) {
            log.warn("agent {} ai down rid={} err={}", path, rid, e.getMessage());
            return Result.fail(503, "AI Agent 暂不可用: " + e.getMessage());
        }
    }
}
