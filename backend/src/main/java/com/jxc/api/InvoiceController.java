package com.jxc.api;

import com.jxc.common.Result;
import com.jxc.invoice.InvoiceService;
import org.springframework.web.bind.annotation.*;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/** 销售发票接口。数据流向：开票/作废/列表 → InvoiceService。 */
@RestController
@RequestMapping("/api/invoice")
public class InvoiceController {
    private final InvoiceService invoice;

    public InvoiceController(InvoiceService invoice) {
        this.invoice = invoice;
    }

    public record IssueReq(String saleOrderNo, BigDecimal taxRate) {}

    @PostMapping("/issue")
    public Result<Map<String, Object>> issue(@RequestBody IssueReq req) {
        var user = com.jxc.auth.AuthContext.require(com.jxc.auth.Role.OPERATOR);
        return Result.ok(invoice.issue(req.saleOrderNo(), req.taxRate(), user.username()));
    }

    @PostMapping("/{invoiceNo}/void")
    public Result<Map<String, Object>> voidInv(@PathVariable String invoiceNo) {
        var user = com.jxc.auth.AuthContext.require(com.jxc.auth.Role.ADMIN);
        return Result.ok(invoice.voidInvoice(invoiceNo, user.username()));
    }

    @GetMapping
    public Result<List<Map<String, Object>>> list() {
        return Result.ok(invoice.list());
    }

    @GetMapping("/{invoiceNo}")
    public Result<Map<String, Object>> get(@PathVariable String invoiceNo) {
        return Result.ok(invoice.get(invoiceNo));
    }
}
