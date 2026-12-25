package com.jxc.api;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.BizException;
import com.jxc.common.Result;
import com.jxc.mapper.StocktakeMapper;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;
import java.util.concurrent.ThreadLocalRandom;

/**
 * 功能：库存盘点——快照系统数 → 录实盘 → 差异确认调账（批次⑥）。
 * 数据流向：POST /api/stocktake 快照 stock → POST /{no}/item 录实盘
 *          POST /{no}/confirm → 差异≠0 的行 UPDATE stock(qty+diff, version+1) + stock_flow ADJUST
 * 数据形状：stocktake {stocktake_no:'ST-...', status:'DRAFT'}
 *          item {sku, system_qty:100, actual_qty:98, diff:-2}
 * 状态机：DRAFT → CONFIRMED | CANCELLED；CONFIRMED 后不可改。
 */
@RestController
@RequestMapping("/api/stocktake")
public class StocktakeController {
    private final StocktakeMapper stocktake;
    private final AuditService audit;

    public StocktakeController(StocktakeMapper stocktake, AuditService audit) {
        this.stocktake = stocktake;
        this.audit = audit;
    }

    /** 盘点单列表。 */
    @GetMapping
    public Result<List<Map<String, Object>>> list() {
        AuthContext.requireLogin();
        return Result.ok(stocktake.selectList());
    }

    /** 盘点单详情（含差异行）。 */
    @GetMapping("/{no}")
    public Result<Map<String, Object>> get(@PathVariable String no) {
        AuthContext.requireLogin();
        List<Map<String, Object>> head = stocktake.selectHeadByNo(no);
        if (head.isEmpty()) {
            return Result.fail(404, "盘点单不存在: " + no);
        }
        Map<String, Object> detail = head.get(0);
        long id = ((Number) detail.get("id")).longValue();
        detail.put("items", stocktake.selectItems(id));
        return Result.ok(detail);
    }

    /** 新建盘点单：快照指定仓全部有库存的品项（system_qty=账面数）。 */
    @PostMapping
    @Transactional
    public Result<Map<String, Object>> create(@RequestBody(required = false) Map<String, Object> body) {
        var user = AuthContext.require(Role.OPERATOR);
        String wh = body == null || body.get("warehouse") == null
                ? "MAIN" : String.valueOf(body.get("warehouse"));
        String no = "ST-" + System.currentTimeMillis()
                + String.format("%03d", ThreadLocalRandom.current().nextInt(1000));
        stocktake.insertHead(no, wh, user.username());
        Long id = stocktake.selectIdByNo(no);
        stocktake.insertItemsFromStock(id, wh);
        audit.write(user.username(), "STOCKTAKE_CREATE", "stocktake", no, null, "wh=" + wh);
        return Result.ok(Map.of("stocktake_no", no, "status", "DRAFT",
                "line_count", stocktake.countItems(id)));
    }

    /** 录实盘数（仅 DRAFT）。 */
    @PostMapping("/{no}/item")
    @Transactional
    public Result<Map<String, Object>> setItem(@PathVariable String no,
                                               @RequestBody Map<String, Object> body) {
        var user = AuthContext.require(Role.OPERATOR);
        Map<String, Object> st = head(no);
        if (!"DRAFT".equals(String.valueOf(st.get("status")))) {
            throw BizException.conflict("盘点单已结束，不能改实盘: " + no);
        }
        Long productId = Long.valueOf(String.valueOf(body.get("product_id")));
        int actual = Integer.parseInt(String.valueOf(body.get("actual_qty")));
        if (actual < 0) {
            throw BizException.badRequest("实盘数不能为负");
        }
        int updated = stocktake.updateActual(st.get("id"), productId, actual);
        if (updated == 0) {
            throw BizException.notFound("盘点行不存在: product " + productId);
        }
        audit.write(user.username(), "STOCKTAKE_ITEM", "stocktake", no, null,
                "product=" + productId + " actual=" + actual);
        Integer diff = stocktake.selectDiff(st.get("id"), productId);
        return Result.ok(Map.of("stocktake_no", no, "product_id", productId,
                "actual_qty", actual, "diff", diff));
    }

    /**
     * 确认盘点：所有行必须已录实盘；差异≠0 → 调库存（qty+diff，version+1）+ ADJUST 流水。
     * 系统账面自动校正为实盘数，差异进审计。
     */
    @PostMapping("/{no}/confirm")
    @Transactional
    public Result<Map<String, Object>> confirm(@PathVariable String no) {
        var user = AuthContext.require(Role.OPERATOR);
        Map<String, Object> st = head(no);
        if (!"DRAFT".equals(String.valueOf(st.get("status")))) {
            throw BizException.conflict("盘点单状态不允许确认: " + st.get("status"));
        }
        long id = ((Number) st.get("id")).longValue();
        String wh = String.valueOf(st.get("warehouse"));
        Integer missing = stocktake.countMissing(id);
        if (missing != null && missing > 0) {
            throw BizException.badRequest("还有 " + missing + " 行未录实盘数");
        }
        List<Map<String, Object>> diffs = stocktake.selectDiffRows(id);
        for (Map<String, Object> d : diffs) {
            long pid = ((Number) d.get("product_id")).longValue();
            int diff = ((Number) d.get("diff")).intValue();
            int rows = stocktake.adjustStock(diff, pid, wh);
            if (rows == 0) {
                throw BizException.conflict("库存行不存在或并发冲突: product " + pid);
            }
            stocktake.insertAdjustFlow(pid, wh, diff, no, "盘点调账 diff=" + diff);
        }
        stocktake.confirm(id);
        audit.write(user.username(), "STOCKTAKE_CONFIRM", "stocktake", no,
                "adjusted=" + diffs.size(), "diff_rows=" + diffs.size());
        return Result.ok(Map.of("stocktake_no", no, "status", "CONFIRMED",
                "adjusted_lines", diffs.size()));
    }

    /** 取消（仅 DRAFT）。 */
    @PostMapping("/{no}/cancel")
    @Transactional
    public Result<Map<String, Object>> cancel(@PathVariable String no) {
        var user = AuthContext.require(Role.OPERATOR);
        Map<String, Object> st = head(no);
        if (!"DRAFT".equals(String.valueOf(st.get("status")))) {
            throw BizException.conflict("盘点单状态不允许取消: " + st.get("status"));
        }
        stocktake.cancel(st.get("id"));
        audit.write(user.username(), "STOCKTAKE_CANCEL", "stocktake", no, "DRAFT", "CANCELLED");
        return Result.ok(Map.of("stocktake_no", no, "status", "CANCELLED"));
    }

    private Map<String, Object> head(String no) {
        List<Map<String, Object>> rows = stocktake.selectHeadByNo(no);
        if (rows.isEmpty()) {
            throw BizException.notFound("盘点单不存在: " + no);
        }
        return rows.get(0);
    }
}
