package com.jxc.gl;

import com.jxc.auth.AuthContext;
import com.jxc.common.BizException;
import com.jxc.mapper.GlMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ThreadLocalRandom;

/**
 * 功能：总账凭证——业务事件自动出分录，借贷必须平衡。
 * 数据流向：出库/收款/入库 → postVoucher → gl_entry；查询试算平衡
 * 数据形状：voucher {voucher_no, debit, credit, lines}
 */
@Service
public class GlService {
    private final GlMapper gl;

    public GlService(GlMapper gl) {
        this.gl = gl;
    }

    @Transactional
    public Map<String, Object> postVoucher(String refType, String refId,
                                           List<Line> lines, String remark, String actor) {
        // D3 期间锁定：当前会计期间（YYYY-MM）已结账则禁止入账
        String period = LocalDate.now().toString().substring(0, 7);
        if (isPeriodLocked(period)) {
            throw BizException.conflict("会计期间 " + period + " 已结账，禁止入账");
        }
        if (lines == null || lines.size() < 2) {
            throw BizException.badRequest("凭证至少两条分录");
        }
        BigDecimal dr = BigDecimal.ZERO;
        BigDecimal cr = BigDecimal.ZERO;
        for (Line l : lines) {
            dr = dr.add(nvl(l.debit()));
            cr = cr.add(nvl(l.credit()));
        }
        if (dr.compareTo(cr) != 0) {
            throw BizException.conflict("借贷不平：借 " + dr + " / 贷 " + cr);
        }
        String vno = "GL" + LocalDate.now().toString().replace("-", "")
                + String.format("%04d", ThreadLocalRandom.current().nextInt(10000));
        for (Line l : lines) {
            gl.insertEntry(vno, LocalDate.now(), l.code(),
                    nvl(l.debit()), nvl(l.credit()), refType, refId, remark, actor);
        }
        return Map.of("voucherNo", vno, "debit", dr, "credit", cr, "lineCount", lines.size());
    }

    @Transactional
    public Map<String, Object> onShipped(String saleNo, BigDecimal amount, String actor) {
        return postVoucher("SALE", saleNo, List.of(
                new Line("1122", amount, null),
                new Line("6001", null, amount)
        ), "销售出库确认收入", actor);
    }

    @Transactional
    public Map<String, Object> onPayment(String saleNo, BigDecimal amount, String actor) {
        return postVoucher("PAY", saleNo, List.of(
                new Line("1002", amount, null),
                new Line("1122", null, amount)
        ), "收款核销", actor);
    }

    @Transactional
    public Map<String, Object> onPurchaseStocked(String poNo, BigDecimal amount, String actor) {
        return postVoucher("PO", poNo, List.of(
                new Line("1001", amount, null),
                new Line("2202", null, amount)
        ), "采购入库", actor);
    }

    public List<Map<String, Object>> trialBalance() {
        AuthContext.requireLogin();
        return gl.selectTrialBalance();
    }

    public List<Map<String, Object>> recentEntries(int limit) {
        AuthContext.requireLogin();
        return gl.selectRecentEntries(Math.max(1, Math.min(limit, 100)));
    }

    // ========== D3 会计期间锁定（结账/反结账，ADMIN 操作） ==========

    public boolean isPeriodLocked(String period) {
        List<Map<String, Object>> rows = gl.selectPeriodLock(period);
        return !rows.isEmpty() && ((Number) rows.get(0).get("locked")).intValue() == 1;
    }

    public Map<String, Object> periodState(String period) {
        List<Map<String, Object>> rows = gl.selectPeriodState(period);
        if (rows.isEmpty()) {
            return Map.of("period", period, "locked", false);
        }
        Map<String, Object> r = rows.get(0);
        return Map.of(
                "period", period,
                "locked", ((Number) r.get("locked")).intValue() == 1,
                "locked_by", r.get("locked_by") == null ? "" : r.get("locked_by"),
                "locked_at", r.get("locked_at") == null ? "" : String.valueOf(r.get("locked_at")),
                "unlocked_by", r.get("unlocked_by") == null ? "" : r.get("unlocked_by"));
    }

    public Map<String, Object> lockPeriod(String period, String user) {
        gl.lockPeriod(period, user);
        return periodState(period);
    }

    public Map<String, Object> unlockPeriod(String period, String user) {
        gl.unlockPeriod(period, user);
        return periodState(period);
    }

    private static BigDecimal nvl(BigDecimal v) {
        return v == null ? BigDecimal.ZERO : v;
    }

    public record Line(String code, BigDecimal debit, BigDecimal credit) {}
}
