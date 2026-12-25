package com.jxc.api;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.Result;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/**
 * 功能：审计接口 GET /api/audit（登录即可看，admin 可拉更多）。
 * 数据流向：AuthContext.requireLogin → AuditService.recent
 */
@RestController
@RequestMapping("/api/audit")
public class AuditController {
    private final AuditService audit;

    public AuditController(AuditService audit) {
        this.audit = audit;
    }

    @GetMapping
    public Result<List<Map<String, Object>>> recent(
            @RequestParam(defaultValue = "50") int limit,
            @RequestParam(required = false) String actor,
            @RequestParam(required = false) String action) {
        AuthContext.require(Role.VIEWER);
        int max = AuthContext.current().role() == Role.ADMIN ? 500 : 200;
        return Result.ok(audit.recent(Math.min(limit, max), actor, action));
    }

    /** D1 哈希链校验：全链重算，返回 {ok, checked, legacy, broken_id}。 */
    @GetMapping("/verify")
    public Result<Map<String, Object>> verify() {
        AuthContext.require(Role.VIEWER);
        return Result.ok(audit.verifyChain());
    }
}
