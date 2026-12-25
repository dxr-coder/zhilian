package com.jxc.api;

import com.jxc.common.Result;
import com.jxc.gl.GlService;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/** 总账凭证接口。数据流向：试算平衡/分录查询 → GlService。 */
@RestController
@RequestMapping("/api/gl")
public class GlController {
    private final GlService gl;

    public GlController(GlService gl) {
        this.gl = gl;
    }

    public record PostReq(String refType, String refId, String remark,
                          List<GlService.Line> lines) {}

    @PostMapping("/voucher")
    public Result<Map<String, Object>> post(@RequestBody PostReq req) {
        var user = com.jxc.auth.AuthContext.require(com.jxc.auth.Role.OPERATOR);
        return Result.ok(gl.postVoucher(req.refType(), req.refId(), req.lines(),
                req.remark(), user.username()));
    }

    @GetMapping("/trial-balance")
    public Result<List<Map<String, Object>>> trialBalance() {
        return Result.ok(gl.trialBalance());
    }

    @GetMapping("/entries")
    public Result<List<Map<String, Object>>> entries(@RequestParam(defaultValue = "20") int limit) {
        return Result.ok(gl.recentEntries(limit));
    }

    // ========== D3 会计期间锁定（结账/反结账，仅 ADMIN） ==========

    @GetMapping("/period")
    public Result<Map<String, Object>> periodState(
            @RequestParam(required = false) String period) {
        com.jxc.auth.AuthContext.require(com.jxc.auth.Role.VIEWER);
        String p = (period == null || period.isBlank())
                ? java.time.LocalDate.now().toString().substring(0, 7)
                : period.trim();
        return Result.ok(gl.periodState(p));
    }

    @PostMapping("/period/{period}/lock")
    public Result<Map<String, Object>> lock(@PathVariable String period) {
        var user = com.jxc.auth.AuthContext.require(com.jxc.auth.Role.ADMIN);
        return Result.ok(gl.lockPeriod(period, user.username()));
    }

    @PostMapping("/period/{period}/unlock")
    public Result<Map<String, Object>> unlock(@PathVariable String period) {
        var user = com.jxc.auth.AuthContext.require(com.jxc.auth.Role.ADMIN);
        return Result.ok(gl.unlockPeriod(period, user.username()));
    }
}
