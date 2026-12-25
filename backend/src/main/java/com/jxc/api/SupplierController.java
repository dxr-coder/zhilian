package com.jxc.api;

import com.jxc.audit.AuditService;
import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.BizException;
import com.jxc.common.Result;
import com.jxc.mapper.SupplierMapper;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/**
 * 功能：供应商主数据 + 采购/返利合同（批次①）。
 * 数据流向：GET /api/supplier（kw 模糊搜）→ supplier 表；POST → 审计 audit_log
 *          GET /api/supplier/contracts（kw 搜条款）→ 比价 Agent 的 contract_clause 工具
 * 数据形状：supplier {code:'SUP-MIDEA', name:'美的小家电华东经销', settlement_mode:'BUY', credit_days:30}
 *          contract {contract_no:'CT-2026-001', terms:'…违约金5%…', rebate_clause:'满100万返3%'}
 */
@RestController
@RequestMapping("/api/supplier")
public class SupplierController {
    private final SupplierMapper supplier;
    private final AuditService audit;

    public SupplierController(SupplierMapper supplier, AuditService audit) {
        this.supplier = supplier;
        this.audit = audit;
    }

    /** 供应商列表（kw 可选：名称/编码/联系人模糊）。 */
    @GetMapping
    public Result<List<Map<String, Object>>> list(@RequestParam(required = false) String kw) {
        AuthContext.requireLogin();
        String like = (kw == null || kw.isBlank()) ? null : "%" + kw.trim() + "%";
        return Result.ok(supplier.selectList(like));
    }

    /** 供应商详情 + 其合同。 */
    @GetMapping("/{id}")
    public Result<Map<String, Object>> get(@PathVariable long id) {
        AuthContext.requireLogin();
        List<Map<String, Object>> rows = supplier.selectById(id);
        if (rows.isEmpty()) {
            return Result.fail(404, "供应商不存在");
        }
        Map<String, Object> detail = rows.get(0);
        detail.put("contracts", supplier.selectContracts(id));
        return Result.ok(detail);
    }

    /** 新增供应商（OPERATOR+）。 */
    @PostMapping
    public Result<Map<String, Object>> create(@RequestBody Map<String, Object> body) {
        var user = AuthContext.require(Role.OPERATOR);
        String code = str(body.get("code"));
        String name = str(body.get("name"));
        if (code == null || code.isBlank() || name == null || name.isBlank()) {
            throw BizException.badRequest("code/name 不能为空");
        }
        Integer dup = supplier.countByCode(code);
        if (dup != null && dup > 0) {
            throw BizException.conflict("供应商编码已存在: " + code);
        }
        supplier.insertSupplier(code, name, str(body.get("contact")), str(body.get("phone")),
                str(body.get("region")),
                str(body.getOrDefault("settlement_mode", "BUY")),
                intOf(body.get("credit_days"), 30));
        Long id = supplier.selectIdByCode(code);
        audit.write(user.username(), "SUPPLIER_CREATE", "supplier", code, null, name);
        return Result.ok(Map.of("id", id, "code", code, "name", name));
    }

    /** 合同列表（kw 可选：标题/条款/返点/供应商名模糊）——contract_clause 工具的数据源。 */
    @GetMapping("/contracts")
    public Result<List<Map<String, Object>>> contracts(@RequestParam(required = false) String kw) {
        AuthContext.requireLogin();
        String like = (kw == null || kw.isBlank()) ? null : "%" + kw.trim() + "%";
        return Result.ok(supplier.selectContractList(like));
    }

    /** 新增合同（OPERATOR+）。 */
    @PostMapping("/{supplierId}/contract")
    public Result<Map<String, Object>> addContract(@PathVariable long supplierId,
                                                   @RequestBody Map<String, Object> body) {
        var user = AuthContext.require(Role.OPERATOR);
        List<Map<String, Object>> sup = supplier.selectNameById(supplierId);
        if (sup.isEmpty()) {
            throw BizException.notFound("供应商不存在: " + supplierId);
        }
        String contractNo = str(body.get("contract_no"));
        String title = str(body.get("title"));
        String terms = str(body.get("terms"));
        if (contractNo == null || title == null || terms == null) {
            throw BizException.badRequest("contract_no/title/terms 不能为空");
        }
        Integer dup = supplier.countContractByNo(contractNo);
        if (dup != null && dup > 0) {
            throw BizException.conflict("合同号已存在: " + contractNo);
        }
        supplier.insertContract(supplierId, contractNo,
                str(body.getOrDefault("contract_type", "PURCHASE")),
                title, terms, str(body.get("rebate_clause")),
                str(body.get("start_date")), str(body.get("end_date")));
        audit.write(user.username(), "CONTRACT_CREATE", "supplier_contract", contractNo, null, title);
        return Result.ok(Map.of("contract_no", contractNo, "supplier", sup.get(0).get("name")));
    }

    /** 比价：某 SKU 的各供应商报价（按价格升序）——compare Agent 数据源。 */
    @GetMapping("/quotes")
    public Result<List<Map<String, Object>>> quotes(@RequestParam(required = false) String sku) {
        AuthContext.requireLogin();
        String like = (sku == null || sku.isBlank()) ? "%" : "%" + sku.trim() + "%";
        return Result.ok(supplier.selectQuotes(like));
    }

    private static String str(Object o) {
        return o == null ? null : String.valueOf(o);
    }

    private static int intOf(Object o, int dft) {
        if (o == null) return dft;
        try {
            return Integer.parseInt(String.valueOf(o).trim());
        } catch (NumberFormatException e) {
            return dft;
        }
    }
}
