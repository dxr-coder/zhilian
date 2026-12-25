package com.jxc.approval;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.BizException;
import com.jxc.mapper.ApprovalMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 功能：配置化审批——阈值读 approval_config，审批留痕 approval_record。
 * 数据流向：金额>阈值 的单据迁移 → ApprovalService.needApproval → 无 APPROVED 记录则 409
 *          POST /api/approval/.../approve → 写 record + audit → 再迁移放行。
 * 数据形状：config {biz_type:"PURCHASE", threshold_amt:5000, approver_role:"ADMIN"}
 *          record  {biz_no:"PO...", amount:18000, status:"APPROVED", approver:"admin"}
 */
@Service
public class ApprovalService {
    private final ApprovalMapper approval;
    private final AuditService audit;

    public ApprovalService(ApprovalMapper approval, AuditService audit) {
        this.approval = approval;
        this.audit = audit;
    }

    /** 该业务类型是否需要审批（金额 > 阈值且开启）。 */
    public boolean needApproval(String bizType, BigDecimal amount) {
        Map<String, Object> cfg = findConfig(bizType);
        if (cfg == null || ((Number) cfg.get("enabled")).intValue() != 1) {
            return false;
        }
        BigDecimal th = (BigDecimal) cfg.get("threshold_amt");
        return amount != null && amount.compareTo(th) > 0;
    }

    public BigDecimal threshold(String bizType) {
        Map<String, Object> cfg = findConfig(bizType);
        if (cfg == null) {
            return null;
        }
        return (BigDecimal) cfg.get("threshold_amt");
    }

    /** 是否已有 APPROVED 审批（迁移前置检查）。 */
    public boolean hasApproved(String bizType, String bizNo) {
        Integer n = approval.countApproved(bizType, bizNo);
        return n != null && n > 0;
    }

    /** 未审批就迁移 → 409（面试：金额阈值 + 服务端强制，不是前端藏按钮）。 */
    public void assertCanPass(String bizType, String bizNo, BigDecimal amount) {
        if (needApproval(bizType, amount) && !hasApproved(bizType, bizNo)) {
            throw BizException.conflict("金额 " + amount + " 超过阈值 "
                    + threshold(bizType) + "，需管理员审批后才能 " + bizType + "->ORDERED");
        }
    }

    /** 审批通过（admin）。 */
    @Transactional
    public Map<String, Object> approve(String bizType, String bizNo, String comment) {
        var user = AuthContext.require(Role.ADMIN);
        Map<String, Object> biz = loadBiz(bizType, bizNo);
        BigDecimal amount = (BigDecimal) biz.get("total_amt");
        String status = String.valueOf(biz.get("status"));

        if ("APPROVED".equals(status) || hasApproved(bizType, bizNo)) {
            throw BizException.conflict("该单已审批通过");
        }
        approval.insertRecord(bizType, bizNo, amount, "APPROVED",
                String.valueOf(biz.get("applicant")), user.username(), comment);
        audit.write(user.username(), "APPROVAL_APPROVED", bizType.toLowerCase() + "_order",
                bizNo, status, "APPROVED:" + comment);
        return Map.of("bizNo", bizNo, "status", "APPROVED", "approver", user.username());
    }

    /** 驳回（admin）。驳回后不能迁移，需业务改单。 */
    @Transactional
    public Map<String, Object> reject(String bizType, String bizNo, String comment) {
        var user = AuthContext.require(Role.ADMIN);
        Map<String, Object> biz = loadBiz(bizType, bizNo);
        approval.insertRecord(bizType, bizNo, (BigDecimal) biz.get("total_amt"), "REJECTED",
                String.valueOf(biz.get("applicant")), user.username(), comment);
        audit.write(user.username(), "APPROVAL_REJECTED", bizType.toLowerCase() + "_order",
                bizNo, String.valueOf(biz.get("status")), "REJECTED:" + comment);
        return Map.of("bizNo", bizNo, "status", "REJECTED", "approver", user.username());
    }

    public List<Map<String, Object>> listRecords(String bizNo) {
        return approval.selectRecords(bizNo);
    }

    public List<Map<String, Object>> listConfig() {
        return approval.selectConfigList();
    }

    /** 改阈值（admin，配置中心）。 */
    @Transactional
    public Map<String, Object> updateThreshold(String bizType, BigDecimal threshold, boolean enabled) {
        var user = AuthContext.require(Role.ADMIN);
        if (threshold == null || threshold.signum() < 0) {
            throw BizException.badRequest("阈值必须 ≥ 0");
        }
        Map<String, Object> old = findConfig(bizType);
        if (old == null) {
            approval.insertConfig(bizType, threshold, enabled ? 1 : 0);
        } else {
            approval.updateConfig(bizType, threshold, enabled ? 1 : 0);
        }
        audit.write(user.username(), "APPROVAL_CONFIG", "approval_config", bizType,
                String.valueOf(old == null ? null : old.get("threshold_amt")),
                threshold + "/" + (enabled ? "on" : "off"));
        return Map.of("bizType", bizType, "threshold", threshold, "enabled", enabled);
    }

    private Map<String, Object> findConfig(String bizType) {
        List<Map<String, Object>> rows = approval.selectConfig(bizType);
        return rows.isEmpty() ? null : rows.get(0);
    }

    private Map<String, Object> loadBiz(String bizType, String bizNo) {
        String table = switch (bizType) {
            case "PURCHASE" -> "purchase_order";
            case "SALE" -> "sale_order";
            default -> throw BizException.badRequest("不支持的审批业务类型: " + bizType);
        };
        // ${table} 来自上面 switch 白名单，非用户输入
        List<Map<String, Object>> rows = approval.selectBiz(table, bizNo);
        if (rows.isEmpty()) {
            throw BizException.notFound("单据不存在: " + bizNo);
        }
        Map<String, Object> r = rows.get(0);
        // applicant 兼容：优先 created_by，空则 system
        if (r.get("applicant") == null) {
            r.put("applicant", r.get("created_by") == null ? "system" : r.get("created_by"));
        }
        return r;
    }
}
