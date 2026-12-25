package com.jxc.audit;

import com.jxc.mapper.AuditMapper;
import org.springframework.stereotype.Service;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.Objects;

/**
 * 审计日志：谁在什么时候把什么从 a 改成 b。
 * 数据流向：业务 Service 事务内调用 write() -> audit_log 表
 * 数据形状：action=PURCHASE_TRANSITION, target_type=purchase_order, before/after=状态字符串
 * D1 防篡改：row_hash=SHA256(prev_hash|actor|action|target|before|after) 哈希链，
 *            事务内 SELECT...FOR UPDATE 锁末行防并发分叉；verifyChain() 全链校验。
 */
@Service
public class AuditService {
    private final AuditMapper audit;

    public AuditService(AuditMapper audit) {
        this.audit = audit;
    }

    public void write(String actor, String action, String targetType,
                      String targetId, String before, String after) {
        String a = actor == null ? "system" : actor;
        String prev = null;
        try {
            // FOR UPDATE：同事务内锁末行，两并发事务不会读到同一 prev（防链分叉）
            List<Map<String, Object>> last = audit.selectLastRowHash();
            if (!last.isEmpty() && last.get(0).get("row_hash") != null) {
                prev = String.valueOf(last.get(0).get("row_hash"));
            }
        } catch (Exception e) {
            prev = null; // V3 迁移前无链列：降级普通插入
        }
        String rowHash = sha256Hex(nz(prev) + "|" + a + "|" + action + "|"
                + nz(targetType) + "|" + nz(targetId) + "|" + nz(before) + "|" + nz(after));
        try {
            audit.insertWithChain(a, action, targetType, targetId, before, after, prev, rowHash);
        } catch (Exception e) {
            audit.insertLegacy(a, action, targetType, targetId, before, after);
        }
    }

    /**
     * 全链校验：逐行重算 row_hash + 检查与上一链行衔接。
     * 头部 row_hash=NULL 是迁移前存量行（记 legacy 不参与链）；链中出现 NULL 或哈希不符 → 报断裂点。
     * @return {ok, checked, legacy, broken_id} broken_id=-1 无断裂
     */
    public Map<String, Object> verifyChain() {
        List<Map<String, Object>> rows = audit.selectChainRows();
        String expectedPrev = null;
        int legacy = 0;
        int checked = 0;
        long brokenAt = -1;
        for (Map<String, Object> r : rows) {
            long id = ((Number) r.get("id")).longValue();
            String rh = r.get("row_hash") == null ? null : String.valueOf(r.get("row_hash"));
            if (rh == null) {
                if (checked > 0) {
                    brokenAt = id; // 链开始后又出现无链行 → 删除/篡改痕迹
                    break;
                }
                legacy++;
                continue;
            }
            String prev = r.get("prev_hash") == null ? null : String.valueOf(r.get("prev_hash"));
            if (!Objects.equals(prev, expectedPrev)) {
                brokenAt = id;
                break;
            }
            String expect = sha256Hex(nz(prev) + "|" + nz(String.valueOf(r.get("actor")))
                    + "|" + nz(String.valueOf(r.get("action"))) + "|"
                    + nz(str(r.get("target_type"))) + "|" + nz(str(r.get("target_id"))) + "|"
                    + nz(str(r.get("before_val"))) + "|" + nz(str(r.get("after_val"))));
            if (!expect.equals(rh)) {
                brokenAt = id;
                break;
            }
            expectedPrev = rh;
            checked++;
        }
        return Map.of("ok", brokenAt < 0, "checked", checked,
                "legacy", legacy, "broken_id", brokenAt);
    }

    private static String str(Object o) {
        return o == null ? null : String.valueOf(o);
    }

    private static String nz(String s) {
        return s == null ? "" : s;
    }

    private static String sha256Hex(String s) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(md.digest(s.getBytes(StandardCharsets.UTF_8)));
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    public List<Map<String, Object>> recent(int limit) {
        return audit.selectRecent(limit);
    }

    /** 过滤查询（工程项 D）：actor/action 关键字模糊，都为空则退化为 recent(limit)。 */
    public List<Map<String, Object>> recent(int limit, String actor, String action) {
        boolean hasActor = actor != null && !actor.isBlank();
        boolean hasAction = action != null && !action.isBlank();
        if (!hasActor && !hasAction) {
            return recent(limit);
        }
        String actorLike = hasActor ? "%" + actor.trim() + "%" : null;
        String actionLike = hasAction ? "%" + action.trim() + "%" : null;
        return audit.selectFiltered(limit, actorLike, actionLike);
    }
}
