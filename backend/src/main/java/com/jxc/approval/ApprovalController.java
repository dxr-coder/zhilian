package com.jxc.approval;

import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.Result;
import com.jxc.mapper.ApprovalMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.client.RestTemplate;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 功能：审批接口——通过/驳回/查记录/改阈值 + AI 风险提示。
 * 数据流向：POST /api/approval/PURCHASE/{no}/approve → ApprovalService.approve（admin）
 *          GET  /api/approval/PURCHASE/{no}/risk → 汇总近10单统计 → Python /api/agent/risk（ReAct：risk_assess→knowledge→FINISH）
 *          GET  /api/approval/{no} → 审批留痕列表
 *          PUT  /api/approval/config → 改阈值（admin）
 * 数据形状：risk out {level,level_cn,score,reasons,summary,source}
 */
@RestController
@RequestMapping("/api/approval")
public class ApprovalController {
    private static final Logger log = LoggerFactory.getLogger(ApprovalController.class);

    private final ApprovalService approval;
    private final ApprovalMapper mapper;
    private final RestTemplate rest;
    private final String aiBaseUrl;

    public ApprovalController(ApprovalService approval,
                              ApprovalMapper mapper,
                              @Value("${jxc.ai-base-url}") String aiBaseUrl) {
        this.approval = approval;
        this.mapper = mapper;
        this.aiBaseUrl = aiBaseUrl;
        SimpleClientHttpRequestFactory factory = new SimpleClientHttpRequestFactory();
        factory.setConnectTimeout(3_000);
        factory.setReadTimeout(120_000); // Agent 多轮 LLM，给足时间
        this.rest = new RestTemplate(factory);
    }

    public record DecideReq(String comment) {}

    @PostMapping("/{bizType}/{bizNo}/approve")
    public Result<Map<String, Object>> approve(@PathVariable String bizType,
                                               @PathVariable String bizNo,
                                               @RequestBody(required = false) DecideReq req) {
        AuthContext.require(Role.ADMIN);
        return Result.ok(approval.approve(bizType, bizNo,
                req == null || req.comment() == null ? "ok" : req.comment()));
    }

    @PostMapping("/{bizType}/{bizNo}/reject")
    public Result<Map<String, Object>> reject(@PathVariable String bizType,
                                              @PathVariable String bizNo,
                                              @RequestBody(required = false) DecideReq req) {
        AuthContext.require(Role.ADMIN);
        return Result.ok(approval.reject(bizType, bizNo,
                req == null || req.comment() == null ? "no" : req.comment()));
    }

    /**
     * AI 审批风险：Java 算近 10 单均值与供应商历史单数，Python 规则+LLM 出等级与说明。
     * GET /api/approval/PURCHASE/{bizNo}/risk （登录即可看，审批人主要用）
     */
    @GetMapping("/{bizType}/{bizNo}/risk")
    public Result<Map<String, Object>> risk(@PathVariable String bizType,
                                            @PathVariable String bizNo) {
        AuthContext.requireLogin();
        if (!"PURCHASE".equalsIgnoreCase(bizType)) {
            return Result.fail(400, "暂只支持采购单风险评估");
        }
        // MyBatis：不存在返回 null（原 JdbcTemplate 抛 EmptyResultDataAccessException）
        Map<String, Object> po = mapper.selectPurchaseByNo(bizNo);
        if (po == null) {
            return Result.fail(404, "采购单不存在: " + bizNo);
        }
        BigDecimal amount = (BigDecimal) po.get("total_amt");
        BigDecimal th = approval.threshold("PURCHASE");
        if (th == null) {
            th = BigDecimal.valueOf(5000);
        }
        // 近 10 单均值（不含本单；聚合查询恒返回一行）
        Map<String, Object> avgRow = mapper.selectRecentAvgExcl(bizNo);
        BigDecimal avg = new BigDecimal(String.valueOf(avgRow.get("a")))
                .setScale(2, RoundingMode.HALF_UP);
        int supplierCnt = mapper.selectSupplierRecentCount(
                String.valueOf(po.get("supplier")), bizNo);

        boolean need = approval.needApproval("PURCHASE", amount);
        Map<String, Object> payload = new HashMap<>();
        payload.put("biz_type", "PURCHASE");
        payload.put("biz_no", bizNo);
        payload.put("amount", amount);
        payload.put("threshold", th);
        payload.put("supplier", po.get("supplier"));
        payload.put("avg_amt", avg);
        payload.put("supplier_cnt", supplierCnt);
        payload.put("created_by", po.get("created_by"));
        payload.put("need_approval", need);
        payload.put("user_role", "admin");

        try {
            HttpHeaders headers = new HttpHeaders();
            headers.setContentType(MediaType.APPLICATION_JSON);
            @SuppressWarnings("unchecked")
            Map<String, Object> ai = rest.postForObject(
                    aiBaseUrl + "/api/agent/risk",
                    new HttpEntity<>(payload, headers),
                    Map.class);
            ai.put("order_status", po.get("status"));
            return Result.ok(ai);
        } catch (Exception e) {
            log.warn("risk assess ai down biz={} err={}", bizNo, e.getMessage());
            // AI 挂了：只给规则内建的轻量提示，不 500
            Map<String, Object> fallback = new HashMap<>();
            fallback.put("level", need ? "medium" : "low");
            fallback.put("level_cn", need ? "中" : "低");
            fallback.put("score", need ? 30 : 0);
            fallback.put("need_approval", need);
            fallback.put("reasons", List.of(
                    need ? "金额超过阈值（AI 解释暂不可用）" : "金额未超阈值（AI 解释暂不可用）"));
            fallback.put("summary", "AI 风险服务暂不可用，仅展示金额阈值判断。");
            fallback.put("source", "java_fallback");
            fallback.put("order_status", po.get("status"));
            return Result.ok(fallback);
        }
    }

    @GetMapping("/{bizNo}")
    public Result<List<Map<String, Object>>> records(@PathVariable String bizNo) {
        AuthContext.requireLogin();
        return Result.ok(approval.listRecords(bizNo));
    }

    @GetMapping("/config")
    public Result<List<Map<String, Object>>> config() {
        AuthContext.requireLogin();
        return Result.ok(approval.listConfig());
    }

    public record ThresholdReq(BigDecimal threshold, Boolean enabled) {}

    @PutMapping("/config/{bizType}")
    public Result<Map<String, Object>> updateConfig(@PathVariable String bizType,
                                                    @RequestBody ThresholdReq req) {
        return Result.ok(approval.updateThreshold(bizType, req.threshold(),
                req.enabled() == null || req.enabled()));
    }
}
